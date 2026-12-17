const SEP = /[,\n]/;

/** KV value `token` may hold several tokens separated by comma / newline. */
export function tokenList(raw: string | null): string[] {
  return (raw ?? "")
    .split(SEP)
    .map((value) => value.trim())
    .filter((value) => value.length > 0);
}

/** Length-safe constant-time comparison (Workers has no timingSafeEqual for strings). */
export function equal(a: string, b: string): boolean {
  let diff = a.length ^ b.length;
  const n = Math.max(a.length, b.length);
  for (let i = 0; i < n; i += 1) {
    diff |= (a.charCodeAt(i) | 0) ^ (b.charCodeAt(i) | 0);
  }
  return diff === 0;
}

export function verify(token: string, raw: string | null): boolean {
  let matched = 0;
  for (const candidate of tokenList(raw)) matched |= Number(equal(candidate, token));
  return matched !== 0;
}
