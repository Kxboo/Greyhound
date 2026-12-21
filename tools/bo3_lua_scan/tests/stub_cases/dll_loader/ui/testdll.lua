-- the C module loader must be gone during a scan: it reached LoadLibrary through package.cpath (2026-12-21 review)
CoD.TestDll = {}
CoD.TestDll.new = function ( menu, controller )
	package.cpath = "C:\\nowhere\\?.dll"
	local loader = package.loaders[3]
	return loader( "nothing" )
end
