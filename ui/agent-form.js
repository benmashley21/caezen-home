/* Pure helpers for the agent editor dialog (agents.js): the tier rung labels and the tool list. No DOM here, so the
   tests run them under Node. The tier resolves the same way set-tier.ps1 does: the lead's rung on the ladder, plus
   the rungs, floored at the last model. */
(() => {
  const RUNG_NAMES = ["Same as lead", "1 below lead", "2 below lead", "3 below lead"];
  const TOOL_NAMES = ["Read", "Grep", "Glob", "Bash", "PowerShell", "Edit", "Write", "NotebookEdit", "WebFetch", "WebSearch", "Agent"];
  const READ_ONLY_TOOLS = ["Read", "Grep", "Glob", "Bash", "PowerShell"];

  // The model a rung resolves to right now, or null when the lead is not on the ladder.
  function tierModel(ladder, lead, rungs) {
    const top = ladder.indexOf(lead);
    if (top < 0) return null;
    return ladder[Math.min(top + rungs, ladder.length - 1)];
  }

  // "2 below lead (haiku)": the rung's name, then the model it resolves to when there is one.
  function rungLabel(rungs, ladder, lead) {
    const model = tierModel(ladder, lead, rungs);
    return model ? `${RUNG_NAMES[rungs]} (${model})` : RUNG_NAMES[rungs];
  }

  // The known tools in dialog order, each with whether the file lists it, then any other names the file lists
  // (kept in file order, so editing the file elsewhere never loses one).
  function toolChoices(tools) {
    const listed = tools || [];
    return {
      known: TOOL_NAMES.map((name) => ({ name, on: listed.includes(name) })),
      extra: listed.filter((name) => !TOOL_NAMES.includes(name)),
    };
  }

  window.CZAgentForm = { RUNG_NAMES, TOOL_NAMES, READ_ONLY_TOOLS, tierModel, rungLabel, toolChoices };
})();
