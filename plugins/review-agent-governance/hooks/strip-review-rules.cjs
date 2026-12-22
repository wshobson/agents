// Prints a Cedar policy without its review rules. evaluate.sh evaluates the
// result while an approval window is open, so every other rule stays active.
//
//   node strip-review-rules.cjs <active policy> <shipped policy>
//
// A review rule is a `forbid` that the shipped policy also has (comments and
// whitespace do not matter), or one annotated @approval("review"). Any other
// rule, including an edited copy of a shipped one, is kept.
"use strict";
const fs = require("fs");

const TOKEN = /\/\/[^\n\r]*|\s+|"(?:\\[\s\S]|[^"\\])*"|\w+|[\s\S]/g;

// Splits a policy into statements: the source text and its tokens, without
// comments and whitespace.
function statements(source) {
  const found = [];
  let text = "";
  let tokens = [];
  for (const [token] of source.matchAll(TOKEN)) {
    if (token === '"') throw new Error("unterminated string");
    text += token;
    if (token.startsWith("//") || !token.trim()) continue;
    tokens.push(token);
    if (token === ";") {
      found.push({ text, tokens });
      text = "";
      tokens = [];
    }
  }
  found.push({ text, tokens });
  return found;
}

// Separates the leading @name("value") annotations from the rule itself.
function parse(tokens) {
  const annotations = {};
  let i = 0;
  while (tokens[i] === "@") {
    const hasValue = tokens[i + 2] === "(";
    annotations[tokens[i + 1]] = hasValue ? tokens[i + 3] : "";
    i += hasValue ? 5 : 2;
  }
  return { annotations, effect: tokens[i], rule: JSON.stringify(tokens.slice(i)) };
}

const [active, shipped] = process.argv.slice(2).map((path) => statements(fs.readFileSync(path, "utf8")));
const shippedRules = new Set(shipped.map(({ tokens }) => parse(tokens).rule));

const kept = active.filter(({ tokens }) => {
  const { annotations, effect, rule } = parse(tokens);
  return !(effect === "forbid" && (annotations.approval === '"review"' || shippedRules.has(rule)));
});
process.stdout.write(kept.map(({ text }) => text).join(""));
