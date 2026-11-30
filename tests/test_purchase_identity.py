from test_addon import exchange as exchange
from test_cennik import analytics_root as analytics_root
from test_sniper import found, game


def test_sniper_rejects_foreign_item_key_before_any_purchase_api(exchange):
    lua = game(exchange)
    found(lua)
    lua.execute(r"""
      local s=Cennik.Sniper;local lot=s.alerts[r.definition.id]
      lot.key.itemID=25;local count=#Game.calls
      local ok,reason,code
      Game.click(function() ok,reason,code=s:Buy(r.definition.id) end)
      assert(not ok and code=='ITEM_IDENTITY_MISMATCH')
      assert(#Game.calls==count and not Cennik.db.pending)
    """)
