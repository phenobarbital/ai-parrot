import { parse, type AnyNode, type CallExpression } from "acorn";

const authGlobals = new Set(["ParrotAuth", "TrocAuth"]);

function literalQuerySlug(call: CallExpression): string | undefined {
  const method = call.callee;
  if (method.type !== "MemberExpression" || method.computed ||
      method.property.type !== "Identifier" || method.property.name !== "query") return;

  let receiver = method.object;
  if (receiver.type === "MemberExpression" && !receiver.computed && receiver.property.type === "Identifier" &&
      receiver.object.type === "Identifier" && ["window", "globalThis"].includes(receiver.object.name)) {
    receiver = receiver.property;
  }
  if (receiver.type !== "Identifier" || !authGlobals.has(receiver.name)) return;

  const arg = call.arguments[0];
  if (arg?.type === "Literal" && typeof arg.value === "string") return arg.value;
  if (arg?.type === "TemplateLiteral" && !arg.expressions.length) return arg.quasis[0].value.cooked ?? undefined;
}

function collect(node: AnyNode, slugs: Set<string>): void {
  if (node.type === "CallExpression") {
    const slug = literalQuerySlug(node);
    if (slug?.trim()) slugs.add(slug);
  }
  for (const value of Object.values(node)) {
    if (Array.isArray(value)) {
      for (const child of value) if (child?.type) collect(child, slugs);
    } else if (value?.type) {
      collect(value, slugs);
    }
  }
}

/**
 * List distinct literal ParrotAuth.query and TrocAuth.query arguments in inline
 * scripts, in first-use order. External scripts and computed slugs are skipped.
 * Throws SyntaxError if an inline JavaScript program cannot be parsed.
 */
export function listQuerySlugs(source: Document | string = document): string[] {
  let root: ParentNode;
  if (typeof source === "string") {
    const template = document.createElement("template");
    template.innerHTML = source;
    root = template.content;
  } else {
    root = source;
  }
  const slugs = new Set<string>();
  for (const script of root.querySelectorAll("script:not([src])")) {
    const type = (script.getAttribute("type") ?? "").trim().toLowerCase();
    if (type && type !== "module" && !/^(?:text|application)\/(?:java|ecma)script$/.test(type)) continue;
    const program = parse(script.textContent ?? "", {
      ecmaVersion: "latest",
      sourceType: type === "module" ? "module" : "script",
    });
    collect(program, slugs);
  }
  return [...slugs];
}
