import { http } from "msw";
import type { Role, User } from "../api/types";
import { returnPath } from "../app/session";
import { base, denied, ok, problem } from "./responses";

const roleKey = "yixue.dev.role";
const emailKey = "yixue.dev.email";
const accountsKey = "yixue.dev.accounts";
const pendingKey = "yixue.dev.registration";
const challenges = new Map<
  string,
  { id: string; sent: number; attempts: number; returnTo: string }
>();
const expiresIn = 300;
const resendAfter = 30;
type Pending = { email: string; expires: number; returnTo: string };

export function role(): Role | null {
  const value = sessionStorage.getItem(roleKey);
  return value === "admin" || value === "user" ? value : null;
}
export function sessionEmail() {
  const currentRole = role();
  return currentRole
    ? (sessionStorage.getItem(emailKey) ??
        `${currentRole === "admin" ? "admin" : "student"}@example.test`)
    : null;
}
function defaultUser(email: string, currentRole: Role): User {
  return {
    id: `dev-${email}`,
    display_name: currentRole === "admin" ? "演示管理员" : "演示同学",
    email,
    role: currentRole,
  };
}
function accounts(): Record<string, User> {
  let stored: Record<string, User> = {};
  try {
    stored = JSON.parse(localStorage.getItem(accountsKey) ?? "{}");
  } catch {
    /* reset invalid demo data */
  }
  return {
    "student@example.test": defaultUser("student@example.test", "user"),
    "admin@example.test": defaultUser("admin@example.test", "admin"),
    ...stored,
  };
}
function pending(): Pending | null {
  try {
    const value = JSON.parse(
      sessionStorage.getItem(pendingKey) ?? "null",
    ) as Pending | null;
    return value && value.expires > Date.now() ? value : null;
  } catch {
    return null;
  }
}
function authenticate(user: User, returnTo: string) {
  sessionStorage.setItem(roleKey, user.role);
  sessionStorage.setItem(emailKey, user.email);
  sessionStorage.removeItem(pendingKey);
  return ok({ status: "authenticated", user, return_to: returnTo });
}

export const authHandlers = [
  http.get(`${base}/auth/me`, () => {
    const currentRole = role();
    const email = sessionEmail();
    if (!currentRole || !email) return denied();
    const known = accounts();
    const user = known[email] ?? defaultUser(email, currentRole);
    localStorage.setItem(
      accountsKey,
      JSON.stringify({ ...known, [email]: user }),
    );
    return ok(user);
  }),
  http.post(`${base}/auth/start`, async ({ request }) => {
    const body = (await request.json()) as {
      email?: string;
      return_to?: string;
    };
    const email = body.email?.trim().toLowerCase() ?? "";
    if (!/^[^\s@]+@(mail2\.sysu\.edu\.cn|example\.test)$/.test(email))
      return problem(
        422,
        "VALIDATION_ERROR",
        "仅支持中大学生邮箱（@mail2.sysu.edu.cn）登录",
      );
    const now = Date.now();
    const previous = challenges.get(email);
    if (previous && now - previous.sent < resendAfter * 1000)
      return problem(429, "RATE_LIMITED", "发送过于频繁，请稍后重试。");
    for (const [address, challenge] of challenges)
      if (now - challenge.sent >= expiresIn * 1000) challenges.delete(address);
    const id = crypto.randomUUID();
    const target = returnPath(
      `?${new URLSearchParams({ return_to: body.return_to ?? "/" })}`,
    );
    challenges.set(email, { id, sent: now, attempts: 0, returnTo: target });
    return ok({
      mode: "code",
      challenge_id: id,
      expires_in: expiresIn,
      resend_after: resendAfter,
    });
  }),
  http.post(`${base}/auth/verify`, async ({ request }) => {
    const body = (await request.json()) as {
      challenge_id?: string;
      code?: string;
    };
    const entry = [...challenges].find(
      ([, value]) => value.id === body.challenge_id,
    );
    if (!entry || Date.now() - entry[1].sent >= expiresIn * 1000)
      return problem(409, "CHALLENGE_EXPIRED", "验证码已失效，请重新发送。");
    const [email, challenge] = entry;
    if (challenge.attempts >= 5)
      return problem(429, "RATE_LIMITED", "验证码错误次数过多，请重新发送。");
    if (body.code !== "123456") {
      challenge.attempts++;
      return problem(422, "INVALID_CODE", "验证码不正确，请重新输入。");
    }
    challenges.delete(email);
    const user = accounts()[email];
    if (user) return authenticate(user, challenge.returnTo);
    sessionStorage.removeItem(roleKey);
    sessionStorage.removeItem(emailKey);
    sessionStorage.setItem(
      pendingKey,
      JSON.stringify({
        email,
        expires: Date.now() + 600_000,
        returnTo: challenge.returnTo,
      } satisfies Pending),
    );
    return ok({
      status: "registration_required",
      return_to: challenge.returnTo,
    });
  }),
  http.get(`${base}/auth/registration`, () => {
    const value = pending();
    if (!value)
      return problem(
        401,
        "REGISTRATION_REQUIRED",
        "注册凭据已失效，请重新验证邮箱",
      );
    return ok({
      email: value.email,
      suggested_display_name: value.email.split("@")[0].slice(0, 30),
      return_to: value.returnTo,
      expires_in: Math.max(0, Math.floor((value.expires - Date.now()) / 1000)),
    });
  }),
  http.post(`${base}/auth/register`, async ({ request }) => {
    const value = pending();
    if (!value)
      return problem(
        401,
        "REGISTRATION_REQUIRED",
        "注册凭据已失效，请重新验证邮箱",
      );
    const body = (await request.json()) as { display_name?: string };
    const name = body.display_name?.trim();
    if (
      Object.keys(body).some((key) => key !== "display_name") ||
      !name ||
      name.length > 30 ||
      /\p{C}/u.test(name)
    )
      return problem(422, "VALIDATION_ERROR", "请填写1至30个字符的昵称");
    const known = accounts();
    const user = known[value.email] ?? {
      ...defaultUser(value.email, "user"),
      display_name: name,
    };
    localStorage.setItem(
      accountsKey,
      JSON.stringify({ ...known, [value.email]: user }),
    );
    return authenticate(user, value.returnTo);
  }),
  http.post(`${base}/auth/logout`, () => {
    sessionStorage.removeItem(roleKey);
    sessionStorage.removeItem(emailKey);
    sessionStorage.removeItem(pendingKey);
    return ok(null);
  }),
];
