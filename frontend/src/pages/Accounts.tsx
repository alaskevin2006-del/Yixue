import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type {
  AccountBatch,
  ManagedAccount,
  ProvisionedAccount,
} from "../api/generated/api";
import { sessionQuery } from "../api/queries";
import { Message } from "../components/ui";

export default function AdminAccounts() {
  const queryClient = useQueryClient();
  const session = useQuery(sessionQuery);
  const [keyword, setKeyword] = useState("");
  const [page, setPage] = useState(1);
  const [issued, setIssued] = useState<ProvisionedAccount[]>([]);
  const [copied, setCopied] = useState(false);
  const accounts = useQuery({
    queryKey: ["admin-accounts", page, keyword],
    queryFn: ({ signal }) => api.accounts(page, keyword, signal),
  });
  function refresh() {
    void queryClient.invalidateQueries({ queryKey: ["admin-accounts"] });
  }
  const create = useMutation({
    gcTime: 0,
    mutationFn: api.createAccounts,
    onSuccess: ({ items }) => {
      setIssued(items);
      setCopied(false);
      refresh();
    },
  });
  const reset = useMutation({
    gcTime: 0,
    mutationFn: api.resetAccountPassword,
    onSuccess: (item) => {
      setIssued([item]);
      setCopied(false);
      refresh();
    },
  });
  const toggle = useMutation({
    mutationFn: (account: ManagedAccount) =>
      api.setAccountActive(account.id, !account.active),
    onSuccess: refresh,
  });
  const busy = create.isPending || reset.isPending || toggle.isPending;
  const error = create.error ?? reset.error ?? toggle.error;
  const credentials = issued
    .map(({ account, password }) => `${account.email}\t${password}`)
    .join("\n");

  return (
    <section className="standard-page">
      <h1>账号管理</h1>
      <form
        className="panel account-form"
        onSubmit={(event) => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          const role = data.get("role") === "admin" ? "admin" : "user";
          const entries: AccountBatch["accounts"] = String(
            data.get("accounts") ?? "",
          )
            .split(/\r?\n/)
            .map((line) => line.trim())
            .filter(Boolean)
            .map((line) => {
              const [email, name] = line.split(/[，,\t]/, 2);
              return {
                email: email.trim(),
                display_name: name?.trim() || undefined,
                role,
              };
            });
          reset.reset();
          toggle.reset();
          create.mutate({ accounts: entries });
        }}
      >
        <h2>分配账号</h2>
        <label className="form-field">
          每行一个校内邮箱，可在逗号后加昵称
          <textarea
            className="field"
            name="accounts"
            rows={4}
            maxLength={6000}
            required
          />
        </label>
        <label className="form-field">
          账号角色
          <select className="field" name="role">
            <option value="user">普通用户</option>
            <option value="admin">管理员</option>
          </select>
        </label>
        <button className="button primary" disabled={busy || issued.length > 0}>
          创建账号（每批最多 20 个）
        </button>
      </form>
      {error && (
        <p className="error-text" role="alert">
          {error.message}
        </p>
      )}
      {issued.length > 0 && (
        <section
          className="panel account-form detail-section"
          aria-labelledby="account-passwords"
        >
          <h2 id="account-passwords">新生成的密码</h2>
          <p className="muted">
            密码只在此次操作后显示，请分别私下交给对应同学。
          </p>
          <textarea
            className="field"
            aria-label="邮箱和临时密码"
            rows={Math.min(issued.length + 1, 8)}
            value={credentials}
            readOnly
          />
          <div className="file-actions">
            <button
              className="button"
              onClick={() =>
                void navigator.clipboard.writeText(credentials).then(
                  () => setCopied(true),
                  () => setCopied(false),
                )
              }
            >
              {copied ? "已复制" : "复制"}
            </button>
            <button
              className="button"
              onClick={() => {
                setIssued([]);
                create.reset();
                reset.reset();
              }}
            >
              关闭
            </button>
          </div>
        </section>
      )}
      <section className="detail-section" aria-labelledby="accounts-list">
        <div className="section-header">
          <h2 id="accounts-list">已分配账号</h2>
          <input
            className="field account-search"
            type="search"
            aria-label="按邮箱或昵称查找账号"
            placeholder="按邮箱或昵称查找"
            value={keyword}
            onChange={(event) => {
              setKeyword(event.target.value);
              setPage(1);
            }}
          />
        </div>
        {accounts.isPending && <Message title="正在加载账号…" busy />}
        {accounts.isError && (
          <Message
            title={accounts.error.message}
            action={
              <button
                className="button"
                onClick={() => void accounts.refetch()}
              >
                重试
              </button>
            }
          />
        )}
        {accounts.data?.items.length === 0 && (
          <Message title="没有匹配的账号" />
        )}
        {accounts.data && accounts.data.items.length > 0 && (
          <>
            <ul className="panel file-list account-list">
              {accounts.data.items.map((account) => (
                <li key={account.id}>
                  <div className="file-info">
                    <strong>{account.display_name}</strong>
                    <p className="muted">
                      {account.email} ·{" "}
                      {account.role === "admin" ? "管理员" : "普通用户"} ·{" "}
                      {account.active ? "启用" : "已停用"}
                      {account.has_password ? "" : " · 未设置密码"}
                    </p>
                  </div>
                  {account.id !== session.data?.id && (
                    <div className="file-actions">
                      <button
                        className="button"
                        disabled={busy || issued.length > 0}
                        onClick={() => {
                          if (
                            !window.confirm(
                              `为 ${account.display_name} 生成新密码并退出其现有会话？`,
                            )
                          )
                            return;
                          create.reset();
                          toggle.reset();
                          reset.mutate(account.id);
                        }}
                      >
                        重置密码
                      </button>
                      <button
                        className="button"
                        disabled={busy}
                        onClick={() => {
                          if (
                            account.active &&
                            !window.confirm(
                              `停用 ${account.display_name} 并退出其现有会话？`,
                            )
                          )
                            return;
                          create.reset();
                          reset.reset();
                          toggle.mutate(account);
                        }}
                      >
                        {account.active ? "停用" : "启用"}
                      </button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
            <div className="pagination">
              <button
                className="button"
                disabled={page <= 1}
                onClick={() => setPage((value) => value - 1)}
              >
                上一页
              </button>
              <span>
                第 {page} 页 · {accounts.data.total} 个账号
              </span>
              <button
                className="button"
                disabled={page * accounts.data.page_size >= accounts.data.total}
                onClick={() => setPage((value) => value + 1)}
              >
                下一页
              </button>
            </div>
          </>
        )}
      </section>
    </section>
  );
}

export function ChangePassword() {
  const [notice, setNotice] = useState("");
  const change = useMutation({
    gcTime: 0,
    mutationFn: (data: FormData) =>
      api.changePassword(String(data.get("current")), String(data.get("next"))),
  });
  return (
    <section className="standard-page">
      <Link to="/profile" className="text-link">
        返回个人中心
      </Link>
      <h1>修改密码</h1>
      <form
        className="panel account-form change-password-form"
        onSubmit={async (event) => {
          event.preventDefault();
          const form = event.currentTarget;
          const data = new FormData(form);
          change.reset();
          if (data.get("next") !== data.get("confirmation")) {
            setNotice("两次输入的新密码不一致。");
            return;
          }
          setNotice("");
          try {
            await change.mutateAsync(data);
            form.reset();
            change.reset();
            setNotice("密码已更新，其他会话已退出。");
          } catch {
            /* The mutation error is displayed below. */
          }
        }}
      >
        <label className="form-field">
          当前密码
          <input
            className="field"
            name="current"
            type="password"
            autoComplete="current-password"
            required
            maxLength={128}
          />
        </label>
        <label className="form-field">
          新密码（至少 12 个字符）
          <input
            className="field"
            name="next"
            type="password"
            autoComplete="new-password"
            required
            minLength={12}
            maxLength={128}
          />
        </label>
        <label className="form-field">
          确认新密码
          <input
            className="field"
            name="confirmation"
            type="password"
            autoComplete="new-password"
            required
            minLength={12}
            maxLength={128}
          />
        </label>
        {notice && <p role="status">{notice}</p>}
        {change.isError && (
          <p className="error-text" role="alert">
            {change.error.message}
          </p>
        )}
        <button className="button primary" disabled={change.isPending}>
          {change.isPending ? "正在保存…" : "保存新密码"}
        </button>
      </form>
    </section>
  );
}
