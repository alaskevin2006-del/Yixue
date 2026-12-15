import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";
import { api, mockEnabled } from "../api/client";
import { authMethodsQuery, sessionQuery } from "../api/queries";
import { returnPath } from "../app/session";
import { Brand, Message } from "../components/ui";
import postcardPhoto from "../assets/login-postcard.webp";

export default function Login() {
  const queryClient = useQueryClient();
  const session = useQuery(sessionQuery);
  const methods = useQuery(authMethodsQuery);
  const { search } = useLocation();
  const destination = returnPath(search);
  const modeParams = new URLSearchParams(search);
  const wantsRegistration = modeParams.get("flow") === "register";
  modeParams.delete("flow");
  const loginSearch = modeParams.toString();
  modeParams.set("flow", "register");
  const registrationSearch = modeParams.toString();
  const [email, setEmail] = useState("");
  const [method, setMethod] = useState<"password" | "email">("password");
  const [code, setCode] = useState("");
  const [challenge, setChallenge] = useState<{
    challenge_id: string;
    expires_in: number;
    resend_after: number;
    start: number;
  }>();
  const [now, setNow] = useState(Date.now);
  const send = useMutation({
    async mutationFn(address: string) {
      const result = await api.startEmailLogin(address, destination);
      if (result.mode !== "code" || !result.challenge_id)
        throw new Error("未能开始邮箱验证，请重试。");
      return result;
    },
    onSuccess(result) {
      const start = Date.now();
      setChallenge({ ...result, start });
      setNow(start);
      setCode("");
    },
  });
  const resend = Math.max(
    0,
    Math.ceil(
      ((challenge?.start ?? 0) + (challenge?.resend_after ?? 0) * 1000 - now) /
        1000,
    ),
  );
  const expires = Math.max(
    0,
    Math.ceil(
      ((challenge?.start ?? 0) + (challenge?.expires_in ?? 0) * 1000 - now) /
        1000,
    ),
  );
  const verify = useMutation({
    mutationFn: ({ id, value }: { id: string; value: string }) =>
      api.verifyEmail(id, value),
    onSuccess: (result) => {
      queryClient.setQueryData(
        sessionQuery.queryKey,
        result.status === "authenticated" ? result.user : null,
      );
      queryClient.removeQueries({ queryKey: ["registration"] });
    },
  });
  const passwordLogin = useMutation({
    gcTime: 0,
    mutationFn: (password: string) =>
      api.passwordLogin(email.trim(), password, destination),
    onSuccess: ({ user }) =>
      queryClient.setQueryData(sessionQuery.queryKey, user),
  });

  const counting = expires > 0 || resend > 0;
  useEffect(() => {
    if (!counting) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [counting]);

  if (session.isPending) return <Message title="正在检查登录状态…" busy />;
  if (verify.data?.status === "registration_required")
    return <Navigate replace to="/register" />;
  if (session.data)
    return (
      <Navigate
        replace
        to={
          verify.data?.status === "authenticated"
            ? verify.data.return_to
            : destination
        }
      />
    );
  if (methods.isPending) return <Message title="正在加载登录方式…" busy />;
  if (!methods.data)
    return (
      <Message
        title="登录方式加载失败"
        action={
          <button className="button" onClick={() => void methods.refetch()}>
            重试
          </button>
        }
      />
    );
  const registering = methods.data.email && wantsRegistration;
  const passwordMode =
    methods.data.password &&
    (!methods.data.email || (!registering && method === "password"));

  return (
    <main className="login-page">
      <div className="login-frame">
        <div className="login-brand-slot">
          <Brand variant="login" />
        </div>
        <div className="login-intro">
          <div className="login-stamp">
            <figure className="login-stamp-inner">
              <span className="login-postmark" aria-hidden="true">
                SYSU
              </span>
              <img
                className="login-stamp-photo"
                src={postcardPhoto}
                alt="窗边书桌上的笔记本和茶杯"
              />
              <figcaption>
                <span>逸路同行</span> <span>学有所成</span>
              </figcaption>
            </figure>
          </div>
        </div>
        <section className="login-panel" aria-labelledby="login-heading">
          <div className="login-content">
            <h1 id="login-heading">{registering ? "注册逸学" : "登录逸学"}</h1>
            <p className="login-description muted">
              {passwordMode
                ? "使用管理员分配的校内邮箱账号和密码登录"
                : "仅支持 @mail2.sysu.edu.cn 学生邮箱；新同学验证后填写昵称"}
            </p>
            {!registering && methods.data.password && methods.data.email && (
              <button
                type="button"
                className="text-link"
                onClick={() => {
                  setMethod(passwordMode ? "email" : "password");
                  passwordLogin.reset();
                }}
              >
                {passwordMode ? "使用邮箱验证码" : "使用密码"}
              </button>
            )}
            <form
              key={passwordMode ? "password" : "email"}
              className="login-actions"
              onSubmit={(event) => {
                event.preventDefault();
                if (passwordMode) {
                  if (!passwordLogin.isPending) {
                    const value = new FormData(event.currentTarget).get(
                      "password",
                    );
                    if (typeof value === "string") passwordLogin.mutate(value);
                  }
                  return;
                }
                if (send.isPending || verify.isPending) return;
                if (!challenge) send.mutate(email.trim());
                else if (code.trim() && expires)
                  verify.mutate({
                    id: challenge.challenge_id,
                    value: code.trim(),
                  });
              }}
            >
              <label className="form-field" htmlFor="login-email">
                校内邮箱
                <input
                  id="login-email"
                  className="field"
                  type="email"
                  autoComplete="email"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  placeholder="netid@mail2.sysu.edu.cn"
                  required
                  readOnly={
                    passwordMode
                      ? passwordLogin.isPending
                      : Boolean(challenge) || send.isPending
                  }
                />
              </label>
              {passwordMode && (
                <label className="form-field">
                  密码
                  <input
                    name="password"
                    type="password"
                    className="field"
                    autoComplete="current-password"
                    required
                    maxLength={128}
                  />
                </label>
              )}
              {!passwordMode && challenge && (
                <>
                  <label className="form-field" htmlFor="login-code">
                    验证码
                    <input
                      className="field"
                      key={challenge.challenge_id}
                      id="login-code"
                      value={code}
                      onChange={(event) => setCode(event.target.value)}
                      autoComplete="one-time-code"
                      inputMode="numeric"
                      placeholder="输入邮箱验证码"
                      required
                    />
                  </label>
                  <div className="login-links">
                    <button
                      type="button"
                      className="text-link"
                      disabled={send.isPending || verify.isPending}
                      onClick={() => {
                        setChallenge(undefined);
                        send.reset();
                        verify.reset();
                        setCode("");
                      }}
                    >
                      更换邮箱
                    </button>
                    <button
                      type="button"
                      className="text-link"
                      disabled={
                        Boolean(resend) || send.isPending || verify.isPending
                      }
                      onClick={() => {
                        verify.reset();
                        send.mutate(email.trim());
                      }}
                    >
                      {resend ? `${resend} 秒后重发` : "重新发送"}
                    </button>
                  </div>
                  <p className="muted">
                    {expires
                      ? "请输入发送到该邮箱的验证码。"
                      : "验证码已过期，请重新发送。"}
                  </p>
                </>
              )}
              {(passwordMode
                ? passwordLogin.isError
                : send.isError || verify.isError) && (
                <p role="alert" className="error-text">
                  {passwordMode
                    ? passwordLogin.error?.message
                    : (send.error?.message ?? verify.error?.message)}
                </p>
              )}
              <button
                className="button primary"
                disabled={
                  passwordMode
                    ? passwordLogin.isPending
                    : send.isPending ||
                      verify.isPending ||
                      (Boolean(challenge) && !expires)
                }
                type="submit"
              >
                {passwordMode
                  ? passwordLogin.isPending
                    ? "正在登录…"
                    : "登录"
                  : send.isPending
                    ? "正在发送…"
                    : verify.isPending
                      ? "正在验证…"
                      : challenge
                        ? "验证并登录"
                        : "发送验证码"}
              </button>
            </form>
            <div className="login-footer">
              {methods.data.email &&
                (registering ? (
                  <Link
                    className="text-link"
                    to={{ pathname: "/login", search: loginSearch }}
                  >
                    返回登录
                  </Link>
                ) : (
                  <Link
                    className="text-link"
                    to={{ pathname: "/login", search: registrationSearch }}
                  >
                    注册新账号
                  </Link>
                ))}
              {mockEnabled && !passwordMode && (
                <details className="mock-login-note">
                  <summary>本地演示账号</summary>
                  <div>
                    <p>
                      同学 <strong>student@example.test</strong>
                    </p>
                    <p>
                      管理员 <strong>admin@example.test</strong>
                    </p>
                    <p>
                      验证码 <strong>123456</strong>
                    </p>
                  </div>
                </details>
              )}
              <span>仅支持中大学生邮箱</span>
            </div>
          </div>
        </section>
      </div>
    </main>
  );
}
