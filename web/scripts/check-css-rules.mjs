#!/usr/bin/env node
/**
 * Design-system CSS/TSX guardrails enforced via `npm run lint`:
 * - No side accents (left/right accent borders or horizontal inset box-shadows)
 * - No sub-12px font sizes in CSS
 * - No hover lift (negative translateY) in analytical stylesheets
 * - No raw brand hex literals in component stylesheets (use CSS tokens)
 */
import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "..", "app");
const ANALYTICAL_CSS = /(?:globals-flex|globals-vault|globals-ylockers|globals-editorial-viz)\.css$/;
const COMPONENT_CSS = /(?:globals-flex|globals-vault|globals-ylockers)\.css$/;

const CSS_RULES = [
  {
    name: "no-side-accent-inset-shadow",
    pattern: /box-shadow\s*:[^;]*\binset\s+-?(?:0?\.[1-9]|[1-9]\d*(?:\.\d+)?)(?:px|rem|em)\s+0\b/i,
    message: "Side accent via horizontal inset box-shadow is forbidden.",
  },
  {
    name: "no-thick-side-border",
    pattern: /border-(?:left|right|inline-start|inline-end)(?:-width)?\s*:\s*(?:[2-9]|\d{2,})(?:\.\d+)?(?:px|rem|em)\b/i,
    message: "Side border >= 2px (side accent) is forbidden.",
  },
  {
    name: "no-colored-side-border",
    pattern: /border-(?:left|right|inline-start|inline-end)(?:-color)?\s*:[^;]*(?:--accent|--yearn-|--positive|--negative|--viz-|#[0-9a-f]{3,8}\b|rgba?\(|hsla?\()/i,
    message: "Accent or colored side border is forbidden.",
  },
  {
    name: "no-sub-12px-font",
    pattern: /font-size\s*:\s*(?:[0-9]|1[01])(?:\.\d+)?px\b/i,
    message: "Font size below 12px is forbidden.",
  },
  {
    name: "no-hover-lift-analytical",
    fileFilter: (file) => ANALYTICAL_CSS.test(file),
    pattern: /transform\s*:[^;]*translateY\s*\(\s*-/i,
    message: "Hover lift (negative translateY) is forbidden in analytical views.",
  },
  {
    name: "no-raw-brand-hex",
    fileFilter: (file) => COMPONENT_CSS.test(file),
    pattern: /#(?:0657e9|0a0a0a|fafafa|4ade80|f87171)\b/i,
    message: "Use CSS custom properties instead of raw brand hex literals.",
  },
];

const TSX_RULES = [
  {
    name: "no-inline-thick-side-border",
    pattern: /\bborder(?:Left|Right|InlineStart|InlineEnd)(?:Width)?\s*:\s*["'`]?(?:[2-9]|\d{2,})(?:\.\d+)?(?:px|rem|em)?\b/i,
    message: "Inline side border >= 2px (side accent) is forbidden.",
  },
  {
    name: "no-inline-colored-side-border",
    pattern: /\bborder(?:Left|Right|InlineStart|InlineEnd)(?:Color)?\s*:\s*["'`][^"'`]*(?:--accent|--yearn-|--positive|--negative|--viz-|#[0-9a-f]{3,8}\b)/i,
    message: "Inline accent or colored side border is forbidden.",
  },
  {
    name: "no-inline-side-accent-shadow",
    pattern: /\bboxShadow\s*:\s*["'`][^"'`]*\binset\s+-?(?:0?\.[1-9]|[1-9]\d*(?:\.\d+)?)(?:px|rem|em)\s+0\b/i,
    message: "Inline horizontal inset box-shadow (side accent) is forbidden.",
  },
];

function walk(dir, files = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, files);
    else if (/\.(css|ts|tsx)$/.test(entry.name)) files.push(full);
  }
  return files;
}

const violations = [];

for (const file of walk(ROOT)) {
  const isCss = file.endsWith(".css");
  const rules = isCss ? CSS_RULES : TSX_RULES;
  const lines = fs.readFileSync(file, "utf8").split("\n");
  lines.forEach((line, idx) => {
    for (const rule of rules) {
      if (rule.fileFilter && !rule.fileFilter(file)) continue;
      if (rule.pattern.test(line)) {
        violations.push({
          file: path.relative(path.resolve(import.meta.dirname, ".."), file),
          line: idx + 1,
          rule: rule.name,
          message: rule.message,
          text: line.trim(),
        });
      }
    }
  });
}

if (violations.length > 0) {
  console.error("Design guardrail failed:");
  for (const v of violations) {
    console.error(`  ${v.file}:${v.line} [${v.rule}] ${v.message}\n    ${v.text}`);
  }
  process.exit(1);
}
