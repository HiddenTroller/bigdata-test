"use strict";
const assert = require("node:assert/strict");
const S = require("../static/score.js");
const data = require("../data/jochiwon_pcy_bonferroni_rules.json");
const model = require("../data/casualty_tree.json");
assert(S.validRules(data) && S.validTree(model.tree));
assert(!S.validTree({item:"x",n:10}));
assert(!S.validRules({rules:[]}));
const sample = new Set(["시간대:심야(00-06)", "장소중:공동주택"]);
const onlyCas = S.rulesFor(data.rules, sample, "cas");
assert.equal(onlyCas.length, 1);
assert.equal(onlyCas[0].lift_prop, .58);
assert.equal(onlyCas[0].lift_cas, 2.08);
assert.equal(S.points(S.rulesFor(data.rules, sample, "prop")), 0);
const p = {static_basket:["장소중:공동주택"], spatial_bounds:[12,12]};
const env = {time:"시간대:심야(00-06)", season:"계절:겨울", humidity:20, wind:12};
const models = {tree:model.tree,rules:onlyCas};
assert.equal(S.evaluate(p, env, "prop", models).score, 12);
assert.equal(S.evaluate(p, env, "cas", {rules:onlyCas}).score, null);
assert.equal(S.evaluate(p, env, "prop", {tree:model.tree}).score, null);
assert.equal(S.evaluate({...p,spatial_bounds:[12,21]},env,"prop",models).score,null);
assert.equal(S.evaluate({...p,static_basket:[]},env,"cas",models).score,null);
assert.equal(S.humidity(30), "습도:보통(30-60)");
assert.equal(S.humidity(60), "습도:습함(60+)");
for (const rule of data.rules) {
  for(const target of ["prop","cas"]) {
    const r = S.rulesFor(data.rules, new Set(rule.items), target);
    assert.equal(r.length, Number(rule["pass_"+target]));
  }
}
console.log("Score checks passed, including all target-specific rules");
