-- a stand-in for the stock dump (2026-12-21): just enough for the run pass to build a widget, so the run pass's own
-- behaviour is tested without the real dump. No game code is in it.
LUI = LUI or {}
LUI.UIElement = LUI.UIElement or {}
LUI.createMenu = LUI.createMenu or {}
function InheritFrom( parent )
	return setmetatable( {}, { __index = parent } )
end
LUI.UIElement.new = function ()
	return setmetatable( {}, { __index = LUI.UIElement } )
end
CoD = CoD or {}
CoD.Menu = { NewForUIEditor = function ()
	return LUI.UIElement.new()
end }
