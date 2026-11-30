/* Caezen Home preview data: what stands in for the app when the page is opened without it (the browser tests, index.html on
   its own). Sample repo facts, sample chat states, and relink(), which gives sample projects the tree fields the app computes
   in Python. Loaded before app.js; app.js calls these only when there is no app. */
const CZPreview = (() => {
  // Preview only: sample repo facts, so the Git lines show without the app.
  const SAMPLE_GIT = { is_repo: true, toplevel: "(preview)", branch: "main", host: "github.com", owner: "example-owner", repo: "sample-repo", web_url: "https://github.com/example-owner/sample-repo", visibility: "PRIVATE", remote_display: "https://github.com/example-owner/sample-repo.git" };
  // Preview only: sample pinned, archived and finished-background chats, so those views render without the app.
  function sampleStates(d) {
    if (d.chats.some((c) => c.pinned !== undefined)) return;
    d.chats.forEach((c) => Object.assign(c, { pinned: false, archived: false, job: null }));
    if (d.chats[0]) d.chats[0].pinned = true;
    if (d.chats[1]) d.chats[1].archived = true;
    if (d.chats[2]) d.chats[2].job = { id: "9fc45b77", status: "", state: "done" };
  }
  const sampleGit = (d) => {
    if (!d) return d;
    sampleStates(d);
    relink(d);
    d.projects.forEach((p) => { if (!p.misc && !p.is_group && !p.git) p.git = SAMPLE_GIT; });
    const withAgents = d.projects.find((p) => p.path && !p.misc && !p.is_group); // preview: agents.js samples this one
    d.projects.forEach((p) => { p.agent_count = p === withAgents ? 2 : 0; p.skill_count = p === withAgents ? 2 : 0; });
    return d;
  };
  const previewGit = (p) => ({ ok: true, message: "", git: p.misc || p.is_group ? { is_repo: false } : SAMPLE_GIT });

  // Preview only: the app computes these tree fields in Python, so sample data gets them here.
  function relink(d) {
    const by = Object.fromEntries(d.projects.map((p) => [p.key, p]));
    const above = (p) => {
      const out = [];
      for (let cur = by[p.parent]; cur && !out.includes(cur.key); cur = by[cur.parent]) out.push(cur.key);
      return out;
    };
    const ups = Object.fromEntries(d.projects.map((p) => [p.key, above(p)]));
    d.projects.forEach((p) => {
      p.parent = p.parent || "";
      p.is_group = !p.path;
      p.depth = ups[p.key].length;
      p.children = d.projects.filter((c) => c.parent === p.key).map((c) => c.key);
      p.hidden = !!p.archived || ups[p.key].some((k) => !!by[k].archived);
      const own = (x) => !!x.local_only_own && !x.parent && !x.misc;  // only a top-level project's own tick counts; a sub-project follows the one above it
      p.local_only = own(p) || ups[p.key].some((k) => own(by[k]));
    });
    d.projects.forEach((p) => {
      const inside = d.projects.filter((c) => ups[c.key].includes(p.key));
      p.total_chats = d.chats.filter((c) => !c.archived && (c.project === p.key || inside.some((k) => k.key === c.project))).length;
      p.total_memory = (p.memory_count || 0) + inside.reduce((n, c) => n + (c.memory_count || 0), 0);
    });
    return d;
  }

  return { sampleGit, previewGit, relink };
})();
