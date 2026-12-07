// Browser copy of the decision path, used only by the static (GitHub Pages) preview.
// Mirrors dashboard.decision_tab.eval_cell/trace and decision_api.policy.decide.
// tests/test_static_parity.py checks it against the real Python service.
(function (root) {
  const OPS = {'>=': (a, b) => a >= b, '<=': (a, b) => a <= b, '>': (a, b) => a > b, '<': (a, b) => a < b};
  const SEVERITY = {block: 0, review: 1, allow: 2};

  function lookup(ctx, field) {
    let cur = ctx;
    for (const part of field.split('.')) {
      if (cur === null || typeof cur !== 'object' || !(part in cur)) return null;
      cur = cur[part];
    }
    return cur === undefined ? null : cur;
  }

  function evalCell(test, value) {
    if (value === null || value === undefined) return null;
    const t = test.trim();
    for (const op of ['>=', '<=', '>', '<']) {
      if (t.startsWith(op)) {
        const a = Number(value), b = Number(t.slice(op.length).trim());
        return Number.isNaN(a) || Number.isNaN(b) ? false : OPS[op](a, b);
      }
    }
    return t.split(',').map((x) => x.trim().replace(/^['"]|['"]$/g, '')).includes(String(value));
  }

  // ZEN "collect" hit policy: every rule whose conditions all pass.
  function trace(rules, ctx) {
    return rules.map((r) => {
      const conditions = r.conditions.map((c) => {
        const value = lookup(ctx, c.field);
        return {name: c.name, test: c.test, value, pass: evalCell(c.test, value)};
      });
      const fired = conditions.every((c) => c.pass === true);
      const {id, name, description, action, mode, owner, needs_features} = r;
      return {id, name, description, action, mode, owner, needs_features, fired, conditions, reason: r.reason};
    });
  }

  // decision_api.policy.decide, without a model (no model is configured yet).
  function decide(tr, amount, degraded, settings, reasonWords) {
    const active = tr.filter((t) => t.fired && t.mode === 'active').sort((a, b) => SEVERITY[a.action] - SEVERITY[b.action]);
    const reason = (code, source) => ({code, words: reasonWords[code] || code, source});
    const ruleReasons = active.filter((h) => h.action !== 'allow').map((h) => reason(h.reason, 'rule'));
    const dedupe = (rs) => rs.filter((r, i) => rs.findIndex((x) => x.code === r.code) === i).slice(0, 3);
    const actions = new Set(active.map((h) => h.action));
    if (actions.has('block')) return {decision: 'block', reasons: dedupe(ruleReasons), policy: 'An active rule said decline'};
    if (actions.has('allow')) return {decision: 'allow', reasons: [reason('ALLOW_LIST', 'rule')], policy: 'Allow-list rule approved it'};
    if (actions.has('review')) return {decision: 'review', reasons: dedupe(ruleReasons), policy: 'An active rule asked for review'};
    if (degraded && amount >= settings.degraded_review_amount) {
      return {decision: 'review', reasons: dedupe([...ruleReasons, reason('DEGRADED_CHECKS', 'system')]),
        policy: 'Checks unavailable and amount ≥ $500: review'};
    }
    return {decision: 'allow', reasons: dedupe(ruleReasons), policy: 'No rule fired: approve'};
  }

  const api = {lookup, evalCell, trace, decide};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FraudRules = api;
})(typeof window !== 'undefined' ? window : globalThis);
