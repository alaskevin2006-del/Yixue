import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { api, ApiError, mockEnabled } from "../api/client";
import type { Authenticated, RegistrationInfo } from "../api/types";
import { sessionQuery } from "../api/queries";
import { loginPath } from "../app/session";
import { Brand, Message } from "../components/ui";

export default function Register() {
  const queryClient = useQueryClient();
  const [completed, setCompleted] = useState<Authenticated | null>(null);
  const session = useQuery(sessionQuery);
  const pending = useQuery({
    queryKey: ["registration"],
    queryFn: ({ signal }) => api.registration(signal),
    enabled: !session.isPending && !session.data,
    retry: false,
    staleTime: 0,
  });
  if (completed) return <Navigate replace to={completed.return_to} />;
  if (session.isPending) return <Message title="正在检查登录状态…" busy />;
  if (session.data) return <Navigate replace to="/" />;
  if (session.isError)
    return (
      <Message
        title="登录状态检查失败"
        action={
          <button className="button" onClick={() => void session.refetch()}>
            重试
          </button>
        }
      />
    );
  if (pending.isError)
    return (
      <Message
        title={pending.error.message}
        action={
          <Link className="button" to="/login?flow=register">
            重新验证邮箱
          </Link>
        }
      />
    );
  if (!pending.data) return <Message title="正在确认注册信息…" busy />;
  return (
    <RegistrationForm
      pending={pending.data}
      onComplete={(result) => {
        setCompleted(result);
        queryClient.setQueryData(sessionQuery.queryKey, result.user);
        queryClient.removeQueries({ queryKey: ["registration"] });
      }}
    />
  );
}

function RegistrationForm({
  pending,
  onComplete,
}: {
  pending: RegistrationInfo;
  onComplete: (result: Authenticated) => void;
}) {
  const registration = useMutation({
    mutationFn: api.register,
    onSuccess: onComplete,
  });
  const expired =
    registration.error instanceof ApiError &&
    [401, 403, 409].includes(registration.error.status);
  return (
    <main className="login-page">
      <section
        className="panel registration-panel"
        aria-labelledby="registration-heading"
      >
        <Brand variant="login" />
        <h1 id="registration-heading">完成注册</h1>
        {mockEnabled && (
          <p className="muted">本地演示：注册信息仅保存在此浏览器。</p>
        )}
        <p className="muted">
          邮箱 {pending.email} 已验证。确认昵称即可进入逸学，无需设置密码。
        </p>
        <form
          className="login-actions"
          onSubmit={(event) => {
            event.preventDefault();
            if (registration.isPending || expired) return;
            const name = String(
              new FormData(event.currentTarget).get("display_name") ?? "",
            ).trim();
            registration.mutate(name);
          }}
        >
          <label className="form-field" htmlFor="registration-name">
            昵称
            <input
              id="registration-name"
              name="display_name"
              className="field"
              defaultValue={pending.suggested_display_name}
              autoComplete="nickname"
              minLength={1}
              maxLength={30}
              required
              disabled={registration.isPending}
            />
          </label>
          {registration.error && (
            <p role="alert" className="error-text">
              {registration.error.message}
            </p>
          )}
          <button
            className="button primary"
            type="submit"
            disabled={registration.isPending || expired}
          >
            {registration.isPending ? "正在注册…" : "确认并进入"}
          </button>
          {expired && (
            <Link className="text-link" to={loginPath(pending.return_to)}>
              重新验证邮箱
            </Link>
          )}
        </form>
      </section>
    </main>
  );
}
