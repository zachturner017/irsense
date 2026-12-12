// The guild's slate calculator: arithmetic without eval (the page's CSP forbids it, and it is not needed).
// Grammar: expr = term (('+'|'-') term)*; term = power (('*'|'/') power)*; power = unary ('^' power)?;
// unary = ('-'|'+') unary | atom; atom = number | name | name '(' expr ')' | '(' expr ')'.

export const CONSTANTS: Record<string, number> = {
  pi: Math.PI, e: Math.E,
  h: 6.62607015e-34, c: 299792458, k: 1.380649e-23, sigma: 5.670374419e-8,
};
const FUNCS: Record<string, (x: number) => number> = {
  exp: Math.exp, ln: Math.log, log10: Math.log10, sqrt: Math.sqrt, abs: Math.abs,
};

export function calc(src: string): number {
  if (/[\d.]\s+[\d.]/.test(src)) throw new Error("two numbers without an operator");
  const s = src.replace(/\s+/g, "");
  let i = 0;
  const peek = () => s[i];
  const fail = (msg: string): never => {
    throw new Error(msg);
  };
  function expr(): number {
    let v = term();
    while (peek() === "+" || peek() === "-") v = s[i++] === "+" ? v + term() : v - term();
    return v;
  }
  function term(): number {
    let v = power();
    while (peek() === "*" || peek() === "/") v = s[i++] === "*" ? v * power() : v / power();
    return v;
  }
  function power(): number {
    const b = unary();
    if (peek() === "^") {
      i++;
      return b ** power();
    }
    return b;
  }
  function unary(): number {
    if (peek() === "-") {
      i++;
      return -unary();
    }
    if (peek() === "+") {
      i++;
      return unary();
    }
    return atom();
  }
  function atom(): number {
    if (peek() === "(") {
      i++;
      const v = expr();
      if (s[i++] !== ")") fail("missing )");
      return v;
    }
    const num = /^(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?/.exec(s.slice(i));
    if (num) {
      i += num[0].length;
      return Number(num[0]);
    }
    const name = /^[a-zA-Z][a-zA-Z0-9]*/.exec(s.slice(i));
    if (name) {
      i += name[0].length;
      const n = name[0];
      if (peek() === "(") {
        const f = FUNCS[n] ?? fail(`unknown function ${n}`);
        i++;
        const v = expr();
        if (s[i++] !== ")") fail("missing )");
        return f(v);
      }
      return CONSTANTS[n] ?? fail(`unknown name ${n}`);
    }
    return fail(i >= s.length ? "unexpected end" : `unexpected '${s[i]}'`);
  }
  if (!s) fail("empty");
  const v = expr();
  if (i !== s.length) fail(`unexpected '${s[i]}'`);
  return v;
}
