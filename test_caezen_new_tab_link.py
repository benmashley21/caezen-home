"""A New chat tab knows its chat id (claude --session-id), so once the chat has a transcript the tab counts as that chat:
it is saved for reopening, found by tabFor("chat", id), and a dead one reopens as the chat, not as another blank chat.
Runs ui/term.js in the node-vm page from test_caezen_reopen.py. Skipped when Node is not installed."""
import subprocess

import pytest

from test_caezen_reopen import NODE, UI, CASES

PRELUDE = CASES.split("(async () => {")[0]

SCENARIOS = r"""
(async () => {
  const ID = "11111111-2222-4333-8444-555555555555";
  const withId = (p, id = ID) => { p.api.term_open = async (kind, ident) => { p.opens.push(kind + ":" + ident); return { ok: true, session_id: "n" + p.opens.length, title: "T", attached: false, chat_id: kind === "new" ? id : "" }; }; };
  const hasChat = (p) => { p.box.data = { ...p.box.data, chats: [...p.box.data.chats, { id: ID, project: "p1" }] }; };
  {
    const p = page(); load(p); withId(p);
    const t = await p.term.open("new", "p1", { title: "New chat", projectKey: "p1" });
    same(t.chatId, ID, "the tab records the id the app returned");
    assert.ok(p.term.awaitingChat(), "no transcript yet: keep looking often");
    same(p.term.snapshot(), { ids: [], active: null }, "never prompted: not saved, so not reopened as a blank chat");
    assert.strictEqual(p.term.tabFor("chat", ID), null, "not a chat yet");
    assert.ok(!p.term.linkNew(), "nothing to link yet");
    p.term.show(t.sid); await wait(10);
    hasChat(p);
    assert.ok(p.term.linkNew(), "the chat appeared in the data");
    assert.ok(!p.term.awaitingChat(), "the fast poll can stop");
    same(p.term.snapshot(), { ids: [ID], active: ID }, "saved as the chat it is, and the tab in front is the active one");
    same(p.term.tabFor("chat", ID).sid, t.sid, "an open chat is found by its id");
    assert.ok(!p.term.linkNew(), "linking is reported once");
    // opening that chat again with focusExisting shows the tab instead of attaching twice
    p.CZ.term = p.term;
    await p.term.open("chat", ID, { title: "T", focusExisting: true });
    same(p.opens, ["new:p1"], "no second claude for the same chat");
  }
  {
    // a dead tab whose chat exists reopens as that chat; one that never got a transcript reopens as a new chat (as before)
    const p = page({ termOk: false }); load(p); withId(p);
    const t = await p.term.open("new", "p1", { title: "New chat", projectKey: "p1" });
    await wait(20);
    await p.term.reopen(t.sid); await wait(20);
    same(p.opens, ["new:p1", "new:p1"], "no transcript: a new chat again");
    hasChat(p);  // the second tab is "n2"
    await p.term.reopen("n2"); await wait(20);
    same(p.opens.at(-1), "chat:" + ID, "with a transcript: resumed as the chat");
  }
  {
    // adopted after a page reload: the app's term_list carries the id
    const live = [{ session_id: "s7", title: "Newbie", kind: "new", status: "running", attached: false, ident: "p1", chat_id: ID, cols: 80, rows: 24 }];
    const p = page({ live }); load(p); await wait(60);
    same(p.term.tabFor("new", "p1").chatId, ID, "adopted tab keeps its id");
    same(p.term.snapshot().ids, [], "no transcript yet");
    hasChat(p); p.term.linkNew();
    same(p.term.snapshot().ids, [ID], "linked once the chat exists");
  }
  {
    // a session without an id (nothing the app starts now) is waited for as before and never linked
    const live = [{ session_id: "s8", title: "Old", kind: "new", status: "running", attached: false, ident: "p1", cols: 80, rows: 24 }];
    const p = page({ live }); load(p); await wait(60);
    assert.ok(p.term.awaitingChat() && !p.term.linkNew());
  }
  console.log("ok");
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_new_chat_tabs_become_their_chat():
    done = subprocess.run([NODE, "-e", PRELUDE + SCENARIOS, str(UI)], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ok"
