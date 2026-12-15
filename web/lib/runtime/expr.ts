/**
 * Expressions of PRD 11.10, used in transitions, option conditions, `requires` and `end_rules`.
 *
 *   expr := or
 *   or   := and ( "||" and )*
 *   and  := not ( "&&" not )*
 *   not  := "!" not | atom
 *   atom := FLAG | "true" | "false" | "(" expr ")"
 *   FLAG := [a-z][a-z0-9_]*        must be declared in the front matter
 *
 * A small tokenizer and a recursive descent parser, never `eval`. The same rules are implemented
 * in engine/immerscore/score/expr.py; both pass spec/expr-cases.json. The whole expression is
 * parsed before flags are checked, so a syntax error wins over an unknown flag.
 *
 * Whitespace is what Python's str.isspace() accepts, so both parsers agree on odd characters.
 * Nesting of "(" and "!" is limited to MAX_EXPR_DEPTH levels: deeper input is a syntax error
 * instead of a stack overflow in the player.
 */

export type ExprErrorCode = "syntax" | "unknown_flag";

export class ExprError extends Error {
  readonly code: ExprErrorCode;

  constructor(code: ExprErrorCode, message: string) {
    super(message);
    this.name = "ExprError";
    this.code = code;
  }
}

/** "and" and "or" keep a chain of the same operator flat, like the engine's And and Or. */
export type Expr =
  | { kind: "literal"; value: boolean }
  | { kind: "flag"; name: string }
  | { kind: "not"; operand: Expr }
  | { kind: "and" | "or"; operands: Expr[] };

/** Deepest nesting of "(" and "!" accepted. Real conditions use a handful of levels. */
export const MAX_EXPR_DEPTH = 100;

type TokenType = "flag" | "true" | "false" | "not" | "and" | "or" | "lparen" | "rparen";

interface Token {
  type: TokenType;
  text: string;
  /** 1-based column, for error messages. */
  column: number;
}

const FLAG_START = /[a-z]/;
const FLAG_REST = /[a-z0-9_]/;
/** The characters Python's str.isspace() accepts (JavaScript's \s differs on a few). */
const WHITESPACE = /[\t\n\v\f\r\x1c-\x1f \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]/;

/** Split the source into tokens. Any character outside the grammar is a syntax error. */
export function tokenize(source: string): Token[] {
  const tokens: Token[] = [];
  let i = 0;
  while (i < source.length) {
    const ch = source.charAt(i);
    const column = i + 1;
    if (WHITESPACE.test(ch)) {
      i += 1;
    } else if (ch === "!") {
      tokens.push({ type: "not", text: ch, column });
      i += 1;
    } else if (ch === "(" || ch === ")") {
      tokens.push({ type: ch === "(" ? "lparen" : "rparen", text: ch, column });
      i += 1;
    } else if ((ch === "&" || ch === "|") && source.charAt(i + 1) === ch) {
      tokens.push({ type: ch === "&" ? "and" : "or", text: ch + ch, column });
      i += 2;
    } else if (FLAG_START.test(ch)) {
      let end = i + 1;
      while (end < source.length && FLAG_REST.test(source.charAt(end))) {
        end += 1;
      }
      const word = source.slice(i, end);
      const type: TokenType = word === "true" || word === "false" ? word : "flag";
      tokens.push({ type, text: word, column });
      i = end;
    } else {
      throw new ExprError("syntax", `unexpected character '${ch}' at column ${column}`);
    }
  }
  return tokens;
}

/** Parse an expression. Throws ExprError("syntax") on any grammar error. Flags are not checked here. */
export function parseExpr(source: string): Expr {
  const tokens = tokenize(source);
  let pos = 0;
  let depth = 0;

  const peek = (): Token | undefined => tokens[pos];

  const fail = (expected: string): never => {
    const token = peek();
    const found = token ? `'${token.text}' at column ${token.column}` : "end of expression";
    throw new ExprError("syntax", `expected ${expected}, found ${found}`);
  };

  /** Enter one level of "(" or "!". Fails before the call stack does. */
  const deeper = (): void => {
    depth += 1;
    if (depth > MAX_EXPR_DEPTH) {
      throw new ExprError("syntax", `expression nested too deeply (more than ${MAX_EXPR_DEPTH} levels)`);
    }
  };

  const parseOr = (): Expr => {
    const operands = [parseAnd()];
    while (peek()?.type === "or") {
      pos += 1;
      operands.push(parseAnd());
    }
    return operands.length === 1 ? (operands[0] as Expr) : { kind: "or", operands };
  };

  const parseAnd = (): Expr => {
    const operands = [parseNot()];
    while (peek()?.type === "and") {
      pos += 1;
      operands.push(parseNot());
    }
    return operands.length === 1 ? (operands[0] as Expr) : { kind: "and", operands };
  };

  const parseNot = (): Expr => {
    if (peek()?.type === "not") {
      pos += 1;
      deeper();
      const operand = parseNot();
      depth -= 1;
      return { kind: "not", operand };
    }
    return parseAtom();
  };

  const parseAtom = (): Expr => {
    const token = peek();
    switch (token?.type) {
      case "flag":
        pos += 1;
        return { kind: "flag", name: token.text };
      case "true":
      case "false":
        pos += 1;
        return { kind: "literal", value: token.type === "true" };
      case "lparen": {
        pos += 1;
        deeper();
        const inner = parseOr();
        if (peek()?.type !== "rparen") {
          fail("')'");
        }
        pos += 1;
        depth -= 1;
        return inner;
      }
      default:
        return fail("a flag, true, false or '('");
    }
  };

  const expr = parseOr();
  if (pos < tokens.length) {
    fail("'&&', '||' or the end of the expression");
  }
  return expr;
}

/** Flags read by an expression, in order of appearance, without duplicates. */
export function exprFlags(expr: Expr): string[] {
  const names: string[] = [];
  const walk = (node: Expr): void => {
    switch (node.kind) {
      case "flag":
        if (!names.includes(node.name)) names.push(node.name);
        return;
      case "not":
        walk(node.operand);
        return;
      case "and":
      case "or":
        node.operands.forEach(walk);
        return;
      case "literal":
        return;
    }
  };
  walk(expr);
  return names;
}

/** Parse an expression, then check that every flag it reads is declared. */
export function compileExpr(source: string, declaredFlags: Iterable<string>): Expr {
  const expr = parseExpr(source);
  const declared = new Set(declaredFlags);
  for (const name of exprFlags(expr)) {
    if (!declared.has(name)) {
      throw new ExprError("unknown_flag", `unknown flag '${name}'`);
    }
  }
  return expr;
}

/** Evaluate a parsed expression. A flag is true when it is in trueFlags. */
export function evaluate(expr: Expr, trueFlags: ReadonlySet<string>): boolean {
  switch (expr.kind) {
    case "literal":
      return expr.value;
    case "flag":
      return trueFlags.has(expr.name);
    case "not":
      return !evaluate(expr.operand, trueFlags);
    case "and":
      return expr.operands.every((operand) => evaluate(operand, trueFlags));
    case "or":
      return expr.operands.some((operand) => evaluate(operand, trueFlags));
  }
}

const parsedCache = new Map<string, Expr>();

/**
 * Evaluate a condition from the manifest: null means always true. Parsed expressions are cached
 * because the same conditions are evaluated at every turn.
 */
export function evalCondition(condition: string | null, trueFlags: Iterable<string>): boolean {
  if (condition === null) {
    return true;
  }
  let expr = parsedCache.get(condition);
  if (expr === undefined) {
    expr = parseExpr(condition);
    parsedCache.set(condition, expr);
  }
  return evaluate(expr, trueFlags instanceof Set ? trueFlags : new Set(trueFlags));
}
