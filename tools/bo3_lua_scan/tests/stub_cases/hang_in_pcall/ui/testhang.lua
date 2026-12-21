-- an endless loop whose work runs inside pcall: the scan must call it a hang at once, not let the pcall catch the hang
-- and run to its time limit (2026-12-21 review)
CoD.TestHang = {}
CoD.TestHang.new = function ( menu, controller )
	while true do
		pcall( function ()
			local x = 0
			for i = 1, 10000000 do
				x = x + i
			end
		end )
	end
end
