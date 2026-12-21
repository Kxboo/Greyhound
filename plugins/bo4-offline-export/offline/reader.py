"""The file reader: Black Ops 4's own storage (the install's Data folder), read without the game running.

The reading is done by bin/bo4_reader.dll (the BO3 compatibility translator's zone reader, loaded in this process only).
It opens the install read-only and writes nothing to it. One process reads one map at a time.
"""
import ctypes as C
import os
import re
import time
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent


class RecipeSlot(C.Structure):
    _fields_ = [('slot', C.c_char * 32), ('image', C.c_char * 160), ('srgb', C.c_int)]


class RecipeConstant(C.Structure):
    _fields_ = [('name', C.c_char * 32), ('value', C.c_float * 4)]


class Recipe(C.Structure):
    _fields_ = [('family', C.c_char * 64), ('slotCount', C.c_int), ('slots', RecipeSlot * 12), ('constantCount', C.c_int), ('constants', RecipeConstant * 96)]


class ModelSurface(C.Structure):
    _fields_ = [('material', C.c_char_p), ('vertexCount', C.c_uint32), ('triCount', C.c_uint32), ('positions', C.c_void_p), ('vertexInfo', C.c_void_p),
                ('indices', C.c_void_p), ('rigidCount', C.c_uint32), ('rigid', C.c_void_p), ('weights', C.c_void_p), ('partBits', C.c_uint32 * 12)]


class Lod(C.Structure):
    _fields_ = [('surfaceCount', C.c_uint32), ('surfaces', C.POINTER(ModelSurface)), ('triangleArea', C.c_float)]


class StaticModel(C.Structure):
    _fields_ = [('name', C.c_char_p), ('lodCount', C.c_uint32), ('lods', C.POINTER(Lod)), ('mins', C.c_float * 3), ('maxs', C.c_float * 3), ('radius', C.c_float),
                ('boneCount', C.c_int), ('rootBoneCount', C.c_int), ('bones', C.c_void_p), ('collmapCount', C.c_int), ('collmaps', C.c_void_p),
                ('collSurfCount', C.c_int), ('contents', C.c_int), ('collSurfs', C.c_void_p)]


class Inst(C.Structure):
    _fields_ = [('model', C.c_uint32), ('origin', C.c_float * 3), ('axis', (C.c_float * 3) * 3), ('scale', C.c_float), ('mins', C.c_float * 3),
                ('maxs', C.c_float * 3), ('contents', C.c_uint32), ('miscGroup', C.c_uint32), ('collisionGroup', C.c_uint32)]


class Texture(C.Structure):
    _fields_ = [('width', C.c_uint32), ('height', C.c_uint32), ('mipCount', C.c_uint32), ('dxgiFormat', C.c_uint32), ('data', C.c_void_p * 16), ('size', C.c_uint32 * 16)]


def find_dll():
    """BO4_READER_DLL, else bin/bo4_reader.dll in the plugin."""
    for p in (os.environ.get('BO4_READER_DLL'), PLUGIN / 'bin' / 'bo4_reader.dll'):
        if p and Path(p).is_file():
            return Path(p)
    return None


def is_install(folder):
    """A Black Ops 4 install: the folder that holds .build.info and Data\\ (Battle.net's storage)."""
    p = Path(folder) if folder else None
    return bool(p and (p / '.build.info').is_file() and (p / 'Data').is_dir())


class ReaderError(Exception):
    pass


class Reader:
    def __init__(self, install):
        dll_path = find_dll()
        if not dll_path:
            raise ReaderError(f'The reader is missing: {PLUGIN / "bin" / "bo4_reader.dll"} (or set BO4_READER_DLL).')
        if not is_install(install):
            raise ReaderError(f'Not a Black Ops 4 install (no .build.info and Data folder): {install}')
        self.install = str(install)
        self.dll = dll = C.CDLL(str(dll_path))
        # the reader wants a folder for per-zone layout notes (<zone>.bo4map); without one a map does not read. None are
        # shipped: it works the layout out itself. The folder lives in the plugin's data, never in either game.
        data = Path(os.environ['GREYHOUND_PLUGIN_DATA']) if os.environ.get('GREYHOUND_PLUGIN_DATA') else PLUGIN / 'plugin_data'
        notes = data / 'zone_maps'
        notes.mkdir(parents=True, exist_ok=True)
        for name, value in (('BO4_SetInstall', self.install), ('BO4_SetCacheFolder', ''), ('BO4_SetMapFolder', str(notes).replace('\\', '/'))):
            fn = getattr(dll, name)
            fn.argtypes = [C.c_char_p]
            fn.restype = None
            fn(value.encode())
        # static models with every level of detail, spline pieces and the models that live in shared zones; no texture
        # prefetch (images are read one by one, only for the materials that are exported)
        for name, args in (('BO4_SetTexturePrefetch', (0,)), ('BO4_SetStaticModels', (1,)), ('BO4_SetSplineModels', (1, 4000000)),
                           ('BO4_SetModelLods', (4,)), ('BO4_SetSharedZoneModels', (1,))):
            fn = getattr(dll, name)
            fn.argtypes = [C.c_int] * len(args)
            fn.restype = None
            fn(*args)
        dll.BO4_ListMaps.argtypes = [C.c_char_p, C.c_char_p, C.c_int]
        dll.BO4_ListMaps.restype = C.c_int
        dll.BO4_LoadMap.argtypes = [C.c_char_p, C.c_void_p, C.c_int]
        dll.BO4_LoadMap.restype = C.c_int
        dll.BO4_GetStaticModels.argtypes = [C.POINTER(C.POINTER(StaticModel)), C.POINTER(C.c_uint32), C.POINTER(C.POINTER(Inst)), C.POINTER(C.c_uint32)]
        dll.BO4_GetStaticModels.restype = C.c_int
        dll.BO2_GetRecipe.argtypes = [C.c_char_p, C.POINTER(Recipe)]
        dll.BO2_GetRecipe.restype = C.c_int
        dll.BO2_GetImage.argtypes = [C.c_char_p, C.POINTER(Texture)]
        dll.BO2_GetImage.restype = C.c_int
        self.map = None
        self.summary = ''
        self.models = {}      # key -> {'placements', 'bones', 'mins', 'maxs', 'lods': [[{'material', 'vertices', 'triangles'}]]}
        self.materials = {}   # key -> {'models', 'family', 'slots', 'constants'}
        self._models_p = None
        self._index = {}

    def list_maps(self):
        """Every map zone in the install, by prefix: {'zm': [...], 'mp': [...], 'wz': [...]}."""
        out = {}
        buf = C.create_string_buffer(1 << 16)
        for kind in ('zm', 'mp', 'wz'):
            n = self.dll.BO4_ListMaps((kind + '_').encode(), buf, len(buf))
            out[kind] = [x for x in buf.value.decode('utf8', 'replace').split(';') if x] if n else []
        return out

    def load(self, game_map):
        """Reads one map (its zone, the shared zones it needs and their texture packs' indexes). About a minute."""
        summary = C.create_string_buffer(1 << 18)
        started = time.perf_counter()
        ok = self.dll.BO4_LoadMap(game_map.encode(), summary, len(summary))
        self.summary = summary.value.decode('utf8', 'replace')
        if not ok:
            raise ReaderError(f'{game_map} did not read: ' + (self.summary[:600] or 'no reason given'))
        self.map = game_map
        models_p, insts_p, n_models, n_insts = C.POINTER(StaticModel)(), C.POINTER(Inst)(), C.c_uint32(), C.c_uint32()
        if not self.dll.BO4_GetStaticModels(C.byref(models_p), C.byref(n_models), C.byref(insts_p), C.byref(n_insts)):
            raise ReaderError(f'{game_map} read, but it holds no static models.')
        self._models_p = models_p
        placements = [0] * n_models.value
        for i in range(n_insts.value):
            if insts_p[i].model < n_models.value:
                placements[insts_p[i].model] += 1
        used = {}
        for k in range(n_models.value):
            m = models_p[k]
            name = (m.name or b'').decode()
            lods = []
            for l in range(m.lodCount):
                lod = m.lods[l]
                surfaces = []
                for s in range(lod.surfaceCount):
                    material = (lod.surfaces[s].material or b'').decode()
                    surfaces.append({'material': material, 'vertices': lod.surfaces[s].vertexCount, 'triangles': lod.surfaces[s].triCount})
                    used.setdefault(material, set()).add(name)
                lods.append(surfaces)
            self.models[name] = {'placements': placements[k], 'bones': m.boneCount, 'mins': list(m.mins), 'maxs': list(m.maxs), 'lods': lods}
            self._index[name] = k
        for name in sorted(used):
            row = {'models': len(used[name])}
            recipe = Recipe()
            if self.dll.BO2_GetRecipe(name.encode(), C.byref(recipe)):
                row['family'] = recipe.family.decode()
                row['slots'] = {recipe.slots[i].slot.decode(): {'image': recipe.slots[i].image.decode(), 'srgb': bool(recipe.slots[i].srgb)}
                                for i in range(min(recipe.slotCount, 12))}
                row['constants'] = {recipe.constants[i].name.decode(): [round(v, 6) for v in recipe.constants[i].value]
                                    for i in range(min(recipe.constantCount, 96))}
            self.materials[name] = row
        return {'seconds': round(time.perf_counter() - started, 1), 'models': len(self.models), 'placements': n_insts.value,
                'materials': len(self.materials), 'zones': self.zones()}

    def zones(self):
        """What was opened, from the reader's own account: [{'zone', 'why'}] (the map's zone first)."""
        out = [{'zone': self.map, 'why': 'the map'}] if self.map else []
        m = re.search(r'; zones: (.*?); stubs', self.summary)
        for zone, why in re.findall(r'(\S+) \(([^)]*)\)', m.group(1) if m else ''):
            out.append({'zone': zone, 'why': why})
        return out

    def model(self, key):
        return self._models_p[self._index[key]]

    def image(self, name):
        """Level 0 of one image as (Texture, bytes) or None."""
        t = Texture()
        if not self.dll.BO2_GetImage(name.encode(), C.byref(t)) or not t.size[0]:
            return None
        return t, C.string_at(t.data[0], t.size[0])
