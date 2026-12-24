import asyncio, unittest
from types import SimpleNamespace
from app.gate import CHAIN, gate_card, gate_next

class FakeClient:
    def __init__(self, joined): self.joined=joined
    async def get_chat_member(self, chat, uid):
        uname=chat.lstrip("@")
        return SimpleNamespace(status="member" if uname in self.joined else "left")

class Gate(unittest.TestCase):
    def test_chain_entry_anime_news_then_next(self):
        m=asyncio.run(gate_next(FakeClient(set()),5))
        self.assertEqual(m[2],"AniWorld_AnimeNews")
        m=asyncio.run(gate_next(FakeClient({"AniWorld_AnimeNews"}),5))
        self.assertEqual(m[2],"weare_sword")
        allj={u for _,_,u in CHAIN}
        self.assertIsNone(asyncio.run(gate_next(FakeClient(allj),5)))
    def test_card_symbol_buttons_no_username_text(self):
        try:
            text,kb=gate_card(CHAIN[0])
        except ModuleNotFoundError:
            self.skipTest("pyrogram not installed locally")
        self.assertNotIn("@im_amane",text)
        labels=[b.text for r in kb.inline_keyboard for b in r]
        self.assertIn("👑 Owner",labels); self.assertIn("✖ Cancel",labels)
if __name__=="__main__": unittest.main()
