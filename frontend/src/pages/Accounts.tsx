import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Plus, X } from "lucide-react";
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

type AccountDraft = {
  id: string;
  email: string;
  displayName: string;
  role: "user" | "admin";
};

function emptyDraft(): AccountDraft {
  return { id: crypto.randomUUID(), email: "", displayName: "", role: "user" };
}

export default function AdminAccounts() {
  const queryClient = useQueryClient();
  const session = useQuery(sessionQuery);
  const [drafts, setDrafts] = useState<AccountDraft[]>(() => [emptyDraft()]);
  const [pasteOpen, setPasteOpen] = useState(false);
  const [pasteText, setPasteText] = useState("");
  const [formNotice, setFormNotice] = useState("");
  const [keyword, setKeyword] = useState("");
  const [page, setPage] = useState(1);
  const [issued, setIssued] = useState<ProvisionedAccount[]>([]);
  const [copiedId, setCopiedId] = useState<string | null>(null);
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
      setCopiedId(null);
      setDrafts([emptyDraft()]);
      setFormNotice("");
      refresh();
    },
  });
  const reset = useMutation({
    gcTime: 0,
    mutationFn: api.resetAccountPassword,
    onSuccess: (item) => {
      setIssued([item]);
      setCopiedId(null);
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
    .map(
      ({ account, password }) =>
        `${account.display_name}\t${account.email}\t${password}`,
    )
    .join("\n");

  function updateDraft(id: string, patch: Partial<AccountDraft>) {
    setDrafts((list) =>
      list.map((item) => (item.id === id ? { ...item, ...patch } : item)),
    );
  }

  function applyPaste() {
    const parsed: AccountDraft[] = pasteText
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean)
      .map((line) => {
        const [email, name] = line.split(/[，,\t]/, 2);
        return {
          id: crypto.randomUUID(),
          email: email.trim(),
          displayName: name?.trim() ?? "",
          role: "user" as const,
        };
      });
    if (!parsed.length) return;
    setDrafts((prev) => {
      const existing = prev.filter(
        (item) => item.email.trim() || item.displayName.trim(),
      );
      return [...existing, ...parsed].slice(0, 20);
    });
    setPasteText("");
    setPasteOpen(false);
    setFormNotice("");
  }

  async function copyText(text: string, key: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(key);
    } catch {
      setCopiedId(null);
    }
  }

  return (
    <section className="standard-page">
      <h1>账号管理</h1>
      <form
        className="panel account-form"
        onSubmit={(event) => {
          event.preventDefault();
          const entries: AccountBatch["accounts"] = drafts
            .map((item) => ({
              email: item.email.trim(),
              display_name: item.displayName.trim() || undefined,
              role: item.role,
            }))
            .filter((item) => item.email);
          if (!entries.length) {
            setFormNotice("请至少填写一个校内邮箱。");
            return;
          }
          setFormNotice("");
          reset.reset();
          toggle.reset();
          create.mutate({ accounts: entries });
        }}
      >
        <div className="section-header account-form-header">
          <div>
            <h2>分配账号</h2>
            <p className="muted account-form-subtitle">
              按行填写校内邮箱、昵称与角色，每批最多 20 个账号。
            </p>
          </div>
          <button
            type="button"
            className="text-link"
            onClick={() => setPasteOpen((open) => !open)}
          >
            {pasteOpen ? "收起批量粘贴" : "从表格批量粘贴"}
          </button>
        </div>
        {pasteOpen && (
          <div className="account-paste-box">
            <label className="form-field">
              粘贴多行名单（支持直接从 Excel 复制「邮箱 + 昵称」两列，自动填入下方表格）
              <textarea
                className="field"
                rows={3}
                placeholder={"zhangsan@mail2.sysu.edu.cn\t张三\nlisi@mail2.sysu.edu.cn\t李四"}
                value={pasteText}
                onChange={(event) => setPasteText(event.target.value)}
              />
            </label>
            <div className="management-buttons">
              <button
                type="button"
                className="button"
                disabled={!pasteText.trim()}
                onClick={applyPaste}
              >
                解析并填入下方
              </button>
              <button
                type="button"
                className="button"
                onClick={() => {
                  setPasteOpen(false);
                  setPasteText("");
                }}
              >
                取消
              </button>
            </div>
          </div>
        )}
        <div className="account-draft-list" role="group" aria-label="待创建账号列表">
          <div className="account-draft-head" aria-hidden="true">
            <span>校内邮箱 *</span>
            <span>昵称（选填）</span>
            <span>账号角色</span>
            <span />
          </div>
          {drafts.map((row, index) => (
            <div className="account-draft-row" key={row.id}>
              <input
                className="field"
                type="email"
                required
                aria-label={`第 ${index + 1} 行校内邮箱`}
                placeholder="netid@mail2.sysu.edu.cn"
                value={row.email}
                onChange={(event) =>
                  updateDraft(row.id, { email: event.target.value })
                }
              />
              <input
                className="field"
                type="text"
                maxLength={30}
                aria-label={`第 ${index + 1} 行昵称`}
                placeholder="留空默认使用邮箱前缀"
                value={row.displayName}
                onChange={(event) =>
                  updateDraft(row.id, { displayName: event.target.value })
                }
              />
              <select
                className="field"
                aria-label={`第 ${index + 1} 行账号角色`}
                value={row.role}
                onChange={(event) =>
                  updateDraft(row.id, {
                    role: event.target.value === "admin" ? "admin" : "user",
                  })
                }
              >
                <option value="user">普通用户</option>
                <option value="admin">管理员</option>
              </select>
              <button
                type="button"
                className="button icon-button"
                aria-label={`移除第 ${index + 1} 行`}
                disabled={drafts.length <= 1}
                onClick={() =>
                  setDrafts((list) => list.filter((item) => item.id !== row.id))
                }
              >
                <X size={16} aria-hidden="true" />
              </button>
            </div>
          ))}
        </div>
        {formNotice && (
          <p className="error-text" role="alert">
            {formNotice}
          </p>
        )}
        <div className="account-form-actions">
          <button
            type="button"
            className="button"
            disabled={busy || drafts.length >= 20}
            onClick={() => setDrafts((list) => [...list, emptyDraft()])}
          >
            <Plus size={16} aria-hidden="true" />
            添加一行（{drafts.length} / 20）
          </button>
          <button className="button primary" disabled={busy || issued.length > 0}>
            {create.isPending
              ? "正在创建…"
              : `创建账号${drafts.length > 1 ? `（${drafts.length} 个）` : ""}`}
          </button>
        </div>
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
          <div className="section-header account-form-header">
            <div>
              <h2 id="account-passwords">新生成的账号与初始密码</h2>
              <p className="muted account-form-subtitle">
                密码仅本次显示，请分别私下发给对应同学，登录后可在「个人中心」自行修改。
              </p>
            </div>
          </div>
          <ul className="upload-queue issued-password-list">
            {issued.map(({ account, password }) => (
              <li key={account.id}>
                <div className="file-info">
                  <span>
                    {account.display_name} · {account.email}
                  </span>
                  <span className="archive-mono">初始密码：{password}</span>
                </div>
                <button
                  type="button"
                  className="button"
                  onClick={() =>
                    void copyText(
                      `逸学账号：${account.email}\n初始密码：${password}\n网址：${window.location.origin}`,
                      account.id,
                    )
                  }
                >
                  <Copy size={14} aria-hidden="true" />
                  {copiedId === account.id ? "已复制" : "复制给同学"}
                </button>
              </li>
            ))}
          </ul>
          <div className="file-actions">
            {issued.length > 1 && (
              <button
                type="button"
                className="button"
                onClick={() => void copyText(credentials, "all")}
              >
                {copiedId === "all" ? "已复制全部" : "复制全部名单"}
              </button>
            )}
            <button
              type="button"
              className="button"
              onClick={() => {
                setIssued([]);
                create.reset();
                reset.reset();
              }}
            >
              我已保存，关闭提示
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
            {(page > 1 ||
              accounts.data.total > accounts.data.page_size) && (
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
                  disabled={
                    page * accounts.data.page_size >= accounts.data.total
                  }
                  onClick={() => setPage((value) => value + 1)}
                >
                  下一页
                </button>
              </div>
            )}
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
