// (2026-12-21) SOURCE NOTE: this is the 11-26 8:38 pm source. The bin\fx\cw_fx_export.exe that ships (built 11-27 1:51 am) also reads
// beams and the effects only scripts start (result.json "script_effects"); that part's source was not kept. Building this file gives
// the older decoder without them: get the shipped one with tools\fetch_plugin_bins.ps1 instead. Build (VS / .NET Framework csc), in bin\fx:
//   csc /out:cw_fx_export.exe /r:HydraX.Library.dll /r:PhilLibX.dll /r:System.Web.Extensions.dll cw_fx_export.cs
// cw_fx_export: the effects a Cold War map places, written as Black Ops 3 effect source (.efx), from the running game (read-only).
//
//   cw_fx_export.exe HASHES.json OUT_FOLDER
//
// HASHES.json   a JSON array of effect hashes as hex text ("a5a741585e602a3" or "0x0A5A741585E602A3"): the effects the map places.
// OUT_FOLDER    receives exported_files\Black Ops Cold War\fx\<effect name>.efx (+ _assets.txt per effect) and result.json:
//               {"effects": [{"hash", "name", "status": "exported" | "failed" | "not loaded", "error", "children": [hash], "wanted": bool}], "asked", "exported"}
// Every effect an asked effect starts (its child effects) is exported too, under its own name, so the names inside the files line up.
// The decoder is HydraX.Library.dll (the effect decompiler); this program only chooses what to export. It never writes to the game.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Web.Script.Serialization;
using HydraX.Library;
using PhilLibX.IO;

class CwFxExport
{
    const ulong Mask = 0xFFFFFFFFFFFFFFF;
    static string Hex(ulong n) { return n.ToString("x"); }

    static int Main(string[] args)
    {
        try
        {
            if (args.Length != 2) { Console.Error.WriteLine("usage: cw_fx_export.exe HASHES.json OUT_FOLDER"); return 2; }
            var j = new JavaScriptSerializer { MaxJsonLength = int.MaxValue };
            var wanted = new List<ulong>();
            foreach (var s in j.Deserialize<string[]>(File.ReadAllText(args[0])))
            {
                var t = s.Trim().ToLowerInvariant(); if (t.StartsWith("0x")) t = t.Substring(2);
                wanted.Add(Convert.ToUInt64(t, 16) & Mask);
            }
            string root = Path.GetFullPath(args[1]);
            Directory.CreateDirectory(root);
            Directory.SetCurrentDirectory(root);          // the library writes to exported_files\ under the current folder

            var procs = Process.GetProcessesByName("BlackOpsColdWar");
            if (procs.Length != 1) { Console.Error.WriteLine("NOT RUNNING: Cold War must be running with the map loaded (found " + procs.Length + " processes)"); return 3; }
            var h = new HydraInstance();
            var g = new BlackOpsColdWar();
            h.Game = g;
            h.Reader = new ProcessReader(procs[0]);
            h.Settings["ExportAssetList"] = "Yes";
            h.Settings["ExportFxPaths"] = "Yes";
            if (!g.Initialize(h)) { Console.Error.WriteLine("NOT SUPPORTED: this build of Cold War is not one the effect decoder knows"); return 4; }

            var pool = HydraInstance.GetAssetPools(g).Single(x => x.Name == "fx");
            var assets = pool.Load(h);
            var byPointer = new Dictionary<long, Asset>();
            var byHash = new Dictionary<ulong, Asset>();
            foreach (var a in assets)
            {
                long p = (long)a.Data;
                if (p < 0x10000 || byPointer.ContainsKey(p)) continue;
                byPointer[p] = a;
                ulong hash = (ulong)h.Reader.ReadInt64(p) & Mask;
                if (!byHash.ContainsKey(hash)) byHash[hash] = a;
            }

            var rows = new List<Dictionary<string, object>>();
            var queue = new Queue<ulong>(wanted.Distinct());
            var seen = new HashSet<ulong>();
            var asked = new HashSet<ulong>(wanted);
            int exported = 0;
            while (queue.Count > 0)
            {
                ulong hash = queue.Dequeue();
                if (!seen.Add(hash)) continue;
                if (seen.Count > 4000) throw new Exception("more than 4000 effects hang together: stopped");
                var row = new Dictionary<string, object> { { "hash", Hex(hash) }, { "wanted", asked.Contains(hash) }, { "name", "" }, { "status", "not loaded" }, { "error", "" }, { "children", new List<string>() } };
                rows.Add(row);
                Asset a;
                if (!byHash.TryGetValue(hash, out a)) continue;
                row["name"] = a.Name;
                var children = new List<string>();
                try
                {
                    long ptr = (long)a.Data;
                    var head = h.Reader.ReadBytes(ptr, 144);
                    int total = BitConverter.ToUInt16(head, 0x1c) + BitConverter.ToUInt16(head, 0x1e) + BitConverter.ToUInt16(head, 0x20);
                    if (total > 2048) throw new Exception("an effect with " + total + " elements is not believable");
                    var elems = total == 0 ? new byte[0] : h.Reader.ReadBytes(BitConverter.ToInt64(head, 0x28), total * 0x340);
                    for (int e = 0; e < total; e++)
                    {
                        int at = e * 0x340, type = elems[at + 0x328], vc = elems[at + 0x332];
                        foreach (int off in new[] { 0x160, 0x168, 0x170, 0x178 })          // effects this element starts (on death, on impact, ...)
                        {
                            long child = BitConverter.ToInt64(elems, at + off);
                            if (byPointer.ContainsKey(child)) children.Add(Hex((ulong)h.Reader.ReadInt64(child) & Mask));
                        }
                        long vp = BitConverter.ToInt64(elems, at);
                        if (type == 14 && vp >= 0x10000)          // an element whose visuals are effects
                        {
                            int vn = Math.Max(1, vc);
                            for (int v = 0; v < vn && v < 512; v++)
                            {
                                long ap = vc <= 1 ? vp : h.Reader.ReadInt64(vp + v * 0x40);
                                if (byPointer.ContainsKey(ap)) children.Add(Hex((ulong)h.Reader.ReadInt64(ap) & Mask));
                            }
                        }
                    }
                    a.Clone().Save(h.ExportFolder, h);
                    row["status"] = "exported";
                    exported++;
                }
                catch (Exception ex)
                {
                    row["status"] = "failed";
                    row["error"] = ex.GetType().Name + ": " + ex.Message;
                }
                row["children"] = children.Distinct().ToList();
                foreach (var c in children.Distinct()) queue.Enqueue(Convert.ToUInt64(c, 16));
            }
            // The lens flares the exported effects name (their _assets.txt lists them as "lensflare,<name>"): written as .klf beside the effects.
            var flareRows = new List<Dictionary<string, object>>();
            try
            {
                var need = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                var fxDir = Path.Combine(root, h.ExportFolder, "fx");
                if (Directory.Exists(fxDir))
                    foreach (var f in Directory.GetFiles(fxDir, "*_assets.txt", SearchOption.AllDirectories))
                        foreach (var line in File.ReadAllLines(f))
                            if (line.StartsWith("lensflare,")) need.Add(line.Substring(10).Trim());
                if (need.Count > 0)
                {
                    var klf = HydraInstance.GetAssetPools(g).FirstOrDefault(x => x.Name == "lensflare");
                    var have = new Dictionary<string, Asset>(StringComparer.OrdinalIgnoreCase);
                    if (klf != null)
                        foreach (var a in klf.Load(h))
                            if (!string.IsNullOrEmpty(a.Name) && !have.ContainsKey(a.Name)) have[a.Name] = a;
                    foreach (var name in need.OrderBy(x => x))
                    {
                        var row = new Dictionary<string, object> { { "name", name }, { "status", "not loaded" }, { "error", "" } };
                        Asset a;
                        if (have.TryGetValue(name, out a))
                        {
                            try { a.Clone().Save(h.ExportFolder, h); row["status"] = "exported"; }
                            catch (Exception ex) { row["status"] = "failed"; row["error"] = ex.GetType().Name + ": " + ex.Message; }
                        }
                        flareRows.Add(row);
                    }
                }
            }
            catch (Exception ex) { flareRows.Add(new Dictionary<string, object> { { "name", "" }, { "status", "failed" }, { "error", ex.GetType().Name + ": " + ex.Message } }); }
            // The materials the exported effects draw with (their _assets.txt lists them as "material,material_<hash> -> ..."): for each one
            // its shader set, its numbers (16 four-float registers a block) and the pictures it binds; the small uncompressed pictures
            // (the colour ramps) are saved whole. -> materials.json. What each number means is decided by the export, not here.
            int matsAsked = 0, matsFound = 0; string matError = "";
            try
            {
                var need = new HashSet<ulong>();
                var fxDir = Path.Combine(root, h.ExportFolder, "fx");
                if (Directory.Exists(fxDir))
                    foreach (var f in Directory.GetFiles(fxDir, "*_assets.txt", SearchOption.AllDirectories))
                        foreach (var line in File.ReadAllLines(f))
                            if (line.StartsWith("material,"))
                            {
                                var tok = line.Substring(9).Trim().Split(' ')[0];
                                int us = tok.LastIndexOf('_');
                                ulong v;
                                if (us >= 0 && ulong.TryParse(tok.Substring(us + 1), System.Globalization.NumberStyles.HexNumber, null, out v)) need.Add(v & Mask);
                            }
                matsAsked = need.Count;
                var mats = new List<object>();
                if (need.Count > 0)
                {
                    var mp = h.Reader.ReadStruct<BlackOpsColdWar.AssetPoolInfo>(g.AssetPoolsAddress + (int)BlackOpsColdWar.AssetPool.material * 0x20);
                    var seenM = new HashSet<ulong>();
                    for (int i = 0; i < mp.PoolSize && seenM.Count < need.Count; i++)
                    {
                        long e = mp.PoolPointer + (long)i * mp.AssetSize; byte[] head;
                        try { head = h.Reader.ReadBytes(e, 344); } catch { continue; }
                        ulong hash = BitConverter.ToUInt64(head, 0) & Mask;
                        if (!need.Contains(hash) || !seenM.Add(hash)) continue;
                        string techset = "";
                        try { long tp = BitConverter.ToInt64(head, 0x28); if (tp > 0x10000) techset = Hex((ulong)h.Reader.ReadInt64(tp) & Mask); } catch { }
                        int nc = head[0x111], ni = head[0x148];
                        string consts = "";
                        try { long cp = BitConverter.ToInt64(head, 0x118); if (nc > 0 && cp > 0x10000) consts = Convert.ToBase64String(h.Reader.ReadBytes(cp, nc * 256)); } catch { }
                        var images = new List<object>();
                        try
                        {
                            long ip = BitConverter.ToInt64(head, 0x30);
                            var table = (ni > 0 && ip > 0x10000) ? h.Reader.ReadBytes(ip, ni * 24) : new byte[0];
                            for (int k = 0; k + 24 <= table.Length; k += 24)
                            {
                                long img = BitConverter.ToInt64(table, k);
                                var row = new Dictionary<string, object> { { "semantic", BitConverter.ToUInt32(table, k + 8).ToString("X8") }, { "slot", BitConverter.ToUInt32(table, k + 20) },
                                    { "hash", "" }, { "format", 0 }, { "width", 0 }, { "height", 0 }, { "data", "" } };
                                try
                                {
                                    if (img > 0x10000)
                                    {
                                        var ih = h.Reader.ReadBytes(img, 0xA8);
                                        row["hash"] = Hex(BitConverter.ToUInt64(ih, 0) & Mask);
                                        uint fmt = BitConverter.ToUInt32(ih, 0x9C); int size = BitConverter.ToInt32(ih, 0x98); long mip = BitConverter.ToInt64(ih, 0x28);
                                        row["format"] = fmt; row["width"] = BitConverter.ToUInt16(ih, 0xA0); row["height"] = BitConverter.ToUInt16(ih, 0xA2);
                                        if ((fmt == 10 || fmt == 28) && mip > 0x10000 && size > 0 && size <= 0x20000) row["data"] = Convert.ToBase64String(h.Reader.ReadBytes(mip, size));
                                    }
                                }
                                catch { }
                                images.Add(row);
                            }
                        }
                        catch { }
                        mats.Add(new Dictionary<string, object> { { "hash", Hex(hash) }, { "techset", techset }, { "blocks", nc }, { "constants", consts }, { "images", images } });
                    }
                    matsFound = mats.Count;
                }
                File.WriteAllText(Path.Combine(root, "materials.json"), j.Serialize(new Dictionary<string, object> { { "schema", "cw-fx-materials-v1" }, { "asked", matsAsked }, { "materials", mats } }));
            }
            catch (Exception ex) { matError = ex.GetType().Name + ": " + ex.Message; }
            Console.WriteLine("effect materials: " + matsFound + " read of " + matsAsked + (matError == "" ? "" : "  FAILED: " + matError));
            var result = new Dictionary<string, object> { { "schema", "cw-fx-export-v1" }, { "asked", wanted.Distinct().Count() }, { "exported", exported }, { "lensflares", flareRows },
                { "materials_asked", matsAsked }, { "materials_read", matsFound }, { "materials_error", matError },
                { "folder", Path.Combine(root, h.ExportFolder, "fx") }, { "effects", rows } };
            File.WriteAllText(Path.Combine(root, "result.json"), j.Serialize(result));
            Console.WriteLine("lens flares: " + flareRows.Count(r => (string)r["status"] == "exported") + " exported of " + flareRows.Count);
            Console.WriteLine("effects: " + exported + " exported of " + rows.Count + " (" + wanted.Distinct().Count() + " asked for, the rest are effects they start)");
            return rows.Any(r => (string)r["status"] != "exported") ? 1 : 0;
        }
        catch (Exception e) { Console.Error.WriteLine(e); return 5; }
    }
}
