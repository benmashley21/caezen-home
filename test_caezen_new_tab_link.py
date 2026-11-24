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
  {
    // a chat row asks with focusExisting (ui/app.js openChat): a live tab is shown with no term_open call, a dead one is
    // not "existing", so the chat is started again as it always was
    const row = { title: "C", projectKey: "p1", focusExisting: true };
    const p = page(); load(p); withId(p);
    const t = await p.term.open("chat", "c2", row);
    const again = await p.term.open("chat", "c2", row);
    same([again.sid, p.opens], [t.sid, ["chat:c2"]], "live tab: the same tab, no second term_open");
    same(p.view.v, "term:" + t.sid, "and it is in front");
    const d = page({ termOk: false }); load(d); withId(d);
    const dead = await d.term.open("chat", "c2", row);
    await wait(20);
    const fresh = await d.term.open("chat", "c2", row);
    assert.notStrictEqual(fresh.sid, dead.sid);
    same(d.opens, ["chat:c2", "chat:c2"], "dead tab: the chat is opened again");
  }
  {
    // pop out: a linked New chat tab is that chat, so Windows Terminal resumes it (not a blank chat) and the in-app claude is
    // ended, so one session never has two claudes; an unlinked one still starts a new chat and stays
    const calls = [];
    const wire = (p, ok = true) => {
      p.CZ.api.open = async (c) => { calls.push(["open", c.id]); return { ok, message: "" }; };
      p.CZ.api.newChat = async (proj) => { calls.push(["newChat", proj.key]); return { ok: true, message: "" }; };
      p.CZ.toast = () => {};
    };
    const p = page(); load(p); withId(p); wire(p);
    const t = await p.term.open("new", "p1", { title: "Named", projectKey: "p1" });
    await p.term.popOut(t.sid);
    same(calls, [["newChat", "p1"]], "no transcript yet: a new chat, as before");
    assert.ok(p.term.has(t.sid), "and the in-app tab stays");
    hasChat(p); p.term.linkNew();
    calls.length = 0;
    await p.term.popOut(t.sid);
    same(calls, [["open", ID]], "linked: the chat itself");
    assert.ok(!p.term.has(t.sid), "the in-app session is ended once it is open in Windows Terminal");
    const c = page(); load(c); withId(c); wire(c, false);
    const k = await c.term.open("chat", "c2", { title: "Two", projectKey: "p1" });
    calls.length = 0;
    await c.term.popOut(k.sid);
    same(calls, [["open", "c2"]]);
    assert.ok(c.term.has(k.sid), "a failed pop-out leaves the tab alone");
    wire(c);
    await c.term.popOut(k.sid);
    assert.ok(!c.term.has(k.sid), "a chat tab moves to Windows Terminal too");
  }
  {
    // an unprompted New chat tab stops asking for the faster polling after 5 minutes (the slow poll still finds it)
    const p = page(); load(p); withId(p);
    const t = await p.term.open("new", "p1", { title: "Idle", projectKey: "p1" });
    assert.ok(p.term.awaitingChat(), "fresh");
    t.at -= 4 * 60000;
    assert.ok(p.term.awaitingChat(), "4 minutes in: still looking often");
    t.at -= 2 * 60000;
    assert.ok(!p.term.awaitingChat(), "6 minutes in: back to the slow poll");
    hasChat(p);
    assert.ok(p.term.linkNew(), "and it is still linked when its chat turns up");
  }
  {
    // a page reload with the chat already in the data: the adopted tab is linked at once
    const live = [{ session_id: "s7", title: "Newbie", kind: "new", status: "running", attached: false, ident: "p1", chat_id: ID, cols: 80, rows: 24 }];
    const p = page({ live, data: { projects: [{ key: "p1", color: "#123" }], chats: [{ id: ID, project: "p1" }] } }); load(p); await wait(60);
    same(p.term.snapshot().ids, [ID], "linked on adoption, no poll needed");
  }
  {
    // the chat is moved to another project: the linked tab follows (project and colour)
    const p = page(); load(p); withId(p);
    p.box.data = { projects: [{ key: "p1", color: "#123" }, { key: "p2", color: "#abc" }], chats: [{ id: ID, project: "p1" }] };
    const t = await p.term.open("new", "p1", { title: "T", projectKey: "p1", color: "#123" });
    p.term.linkNew();
    same([t.projectKey, t.color], ["p1", "#123"]);
    p.box.data = { ...p.box.data, chats: [{ id: ID, project: "p2" }] };
    assert.ok(p.term.linkNew(), "reported");
    same([t.projectKey, t.color], ["p2", "#abc"], "the tab follows its chat");
    assert.ok(!p.term.linkNew(), "nothing more to do");
  }
  console.log("ok");
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
def test_new_chat_tabs_become_their_chat():
    done = subprocess.run([NODE, "-e", PRELUDE + SCENARIOS, str(UI)], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "ok"
