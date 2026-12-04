import React, { useEffect, useRef, useState } from "react";
import { Check, Pencil, Plus, Trash2, X } from "lucide-react";
import { AuthUser } from "../api";
import { DeskGroup, GROUP_COLORS, GROUP_TONE, GroupScope, desk } from "./api";
import { Card, ErrorNote } from "./ui";

const NEW_OPT = "__new__";

export const GroupSelect: React.FC<{
  user: AuthUser;
  scope: GroupScope;
  groups: DeskGroup[];
  value: number | "";
  onChange: (groupId: number) => void;
  onGroupsChanged: () => Promise<void> | void;
  onToast: (text: string) => void;
  canCreate?: boolean;
  label?: string;
  testIdPrefix?: string;
}> = ({
  user,
  scope,
  groups,
  value,
  onChange,
  onGroupsChanged,
  onToast,
  canCreate = true,
  label = "กลุ่ม",
  testIdPrefix = "group-select",
}) => {
  const [creating, setCreating] = useState(false);
  const newInputRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (creating) newInputRef.current?.focus();
  }, [creating]);
  const [newName, setNewName] = useState("");
  const [newColor, setNewColor] = useState("sky");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const createNow = async () => {
    const clean = newName.trim();
    if (!clean) {
      setErr("ใส่ชื่อกลุ่มก่อน");
      return;
    }
    setBusy(true);
    setErr(null);
    try {
      const created = await desk.createGroup(user, { scope, name: clean, color: newColor });
      await onGroupsChanged();
      onChange(created.group_id);
      setNewName("");
      setCreating(false);
      onToast(`สร้างกลุ่ม "${created.name}" แล้ว`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "สร้างกลุ่มไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <div className="flex items-center justify-between gap-2 text-[13px] text-slate-700">
        <span>{label}</span>
        {canCreate && !creating && (
          <button
            type="button"
            data-testid={`${testIdPrefix}-new-btn`}
            onClick={() => {
              setCreating(true);
              setErr(null);
            }}
            className="inline-flex items-center gap-1 text-[12px] font-medium text-[#0F6CBD] hover:underline"
          >
            <Plus className="h-3.5 w-3.5" /> สร้างกลุ่มใหม่
          </button>
        )}
      </div>
      <select
        data-testid={`${testIdPrefix}-dropdown`}
        className="f-select mt-1 block w-full"
        value={value === "" ? "" : String(value)}
        onChange={(e) => {
          const v = e.target.value;
          if (v === NEW_OPT) {
            setCreating(true);
            setErr(null);
          } else if (v) {
            onChange(Number(v));
          }
        }}
      >
        {value === "" && <option value="">เลือกกลุ่ม</option>}
        {groups.map((g) => (
          <option key={g.group_id} value={g.group_id}>
            {g.name}
          </option>
        ))}
        {canCreate && <option value={NEW_OPT}>+ สร้างกลุ่มใหม่…</option>}
      </select>

      {creating && (
        <div className="mt-2 rounded-lg border border-sky-200 bg-sky-50/60 p-2.5">
          <div className="flex gap-2">
            <input
              ref={newInputRef}
              data-testid={`${testIdPrefix}-new-input`}
              className="f-input !py-1.5 !text-[13px]"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  void createNow();
                } else if (e.key === "Escape") {
                  setCreating(false);
                  setErr(null);
                }
              }}
              placeholder="พิมพ์ชื่อกลุ่มใหม่ แล้วกด Enter"
              maxLength={80}
            />
            <button
              type="button"
              data-testid={`${testIdPrefix}-create-submit`}
              className="f-btn-primary shrink-0 !px-3 !py-1.5 !text-[13px]"
              disabled={busy}
              onClick={() => void createNow()}
            >
              {busy ? "กำลังสร้าง…" : "เพิ่ม"}
            </button>
            <button
              type="button"
              aria-label="ยกเลิกสร้างกลุ่ม"
              className="f-btn shrink-0 !px-2 !py-1.5"
              onClick={() => {
                setCreating(false);
                setErr(null);
              }}
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] text-slate-500">สีป้าย:</span>
            {GROUP_COLORS.map((c) => (
              <button
                key={c.key}
                type="button"
                aria-label={`สี${c.label}`}
                onClick={() => setNewColor(c.key)}
                className={`h-4 w-4 rounded-full ${c.dot} ${newColor === c.key ? "ring-2 ring-[#0F6CBD] ring-offset-1" : "opacity-75 hover:opacity-100"}`}
              />
            ))}
          </div>
          {err && <div className="mt-2"><ErrorNote text={err} /></div>}
        </div>
      )}
    </div>
  );
};

const GroupManagerRow: React.FC<{
  group: DeskGroup;
  busy: boolean;
  onRename: (groupId: number, nextName: string) => Promise<void>;
  onDelete: (groupId: number) => Promise<void>;
}> = ({ group, busy, onRename, onDelete }) => {
  const [editing, setEditing] = useState(false);
  const [editName, setEditName] = useState(group.name);
  const [confirming, setConfirming] = useState(false);
  const renameInputRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (editing) renameInputRef.current?.focus();
  }, [editing]);

  const commitRename = async () => {
    await onRename(group.group_id, editName);
    setEditing(false);
  };

  if (editing) {
    return (
      <div className="flex flex-wrap items-center gap-2 px-3 py-2 text-[13px]">
        <input
          ref={renameInputRef}
          className="f-input max-w-xs !py-1 !text-[13px]"
          value={editName}
          onChange={(e) => setEditName(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              void commitRename();
            } else if (e.key === "Escape") {
              setEditing(false);
            }
          }}
        />
        <button type="button" className="f-btn-primary !px-2.5 !py-1 !text-[12px]" disabled={busy} onClick={() => void commitRename()}>
          <Check className="h-3.5 w-3.5" /> บันทึก
        </button>
        <button type="button" className="f-btn !px-2 !py-1 !text-[12px]" onClick={() => setEditing(false)}>ยกเลิก</button>
      </div>
    );
  }

  return (
    <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-[13px]">
      <div className="flex items-center gap-2">
        <span className={`inline-flex rounded-full border px-2.5 py-0.5 text-[12px] font-medium ${GROUP_TONE[group.color] || GROUP_TONE.slate}`}>
          {group.name}
        </span>
        <span className="text-[12px] text-slate-500">{group.total_count} รายการ</span>
        {group.is_default && <span className="text-[11px] text-slate-400">(กลุ่มเริ่มต้น ลบไม่ได้)</span>}
      </div>

      {!group.is_default && (
        <div className="flex items-center gap-1.5">
          {confirming ? (
            <>
              <span className="text-[12px] text-rose-700">ย้ายรายการไป “อื่น ๆ” แล้วยืนยันลบ?</span>
              <button
                type="button"
                className="f-btn !border-rose-300 !bg-rose-50 !px-2.5 !py-1 !text-[12px] text-rose-700"
                disabled={busy}
                onClick={() => void onDelete(group.group_id).then(() => setConfirming(false))}
              >
                ยืนยันลบ
              </button>
              <button type="button" className="f-btn !px-2 !py-1 !text-[12px]" onClick={() => setConfirming(false)}>ยกเลิก</button>
            </>
          ) : (
            <>
              <button
                type="button"
                className="f-btn !px-2 !py-1 !text-[12px]"
                aria-label={`เปลี่ยนชื่อกลุ่ม ${group.name}`}
                onClick={() => {
                  setEditing(true);
                  setEditName(group.name);
                  setConfirming(false);
                }}
              >
                <Pencil className="h-3.5 w-3.5" /> เปลี่ยนชื่อ
              </button>
              <button
                type="button"
                className="f-btn !px-2 !py-1 !text-[12px] text-rose-700"
                aria-label={`ลบกลุ่ม ${group.name}`}
                onClick={() => setConfirming(true)}
              >
                <Trash2 className="h-3.5 w-3.5" /> ลบ
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
};

export const GroupManagerPanel: React.FC<{
  user: AuthUser;
  scope: GroupScope;
  groups: DeskGroup[];
  onChanged: () => Promise<void> | void;
  onToast: (text: string) => void;
  onClose?: () => void;
}> = ({ user, scope, groups, onChanged, onToast, onClose }) => {
  const [name, setName] = useState("");
  const [color, setColor] = useState("sky");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const createGroup = async () => {
    if (!name.trim()) {
      setErr("ใส่ชื่อกลุ่มก่อน");
      return;
    }
    setBusy(true);
    setErr(null);
    try {
      const created = await desk.createGroup(user, { scope, name: name.trim(), color });
      setName("");
      await onChanged();
      onToast(`สร้างกลุ่ม "${created.name}" แล้ว`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "สร้างกลุ่มไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  };

  const renameGroup = async (groupId: number, nextName: string) => {
    if (!nextName.trim()) {
      setErr("ชื่อกลุ่มต้องไม่ว่าง");
      return;
    }
    setBusy(true);
    setErr(null);
    try {
      await desk.patchGroup(user, groupId, { name: nextName.trim() });
      await onChanged();
      onToast("เปลี่ยนชื่อกลุ่มแล้ว");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "แก้ไขชื่อกลุ่มไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  };

  const removeGroup = async (groupId: number) => {
    setBusy(true);
    setErr(null);
    try {
      const r = await desk.deleteGroup(user, groupId);
      await onChanged();
      onToast(r.message);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "ลบกลุ่มไม่สำเร็จ");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card className="mb-5 p-4" data-testid="group-manager-panel">
      <div className="flex items-center justify-between gap-2">
        <div>
          <h2 className="text-[15px] font-semibold text-slate-900">จัดการกลุ่ม</h2>
          <p className="text-[12px] text-slate-500">สร้าง เปลี่ยนชื่อ หรือลบกลุ่ม (รายการในกลุ่มที่ลบจะถูกย้ายไปกลุ่ม “อื่น ๆ” อัตโนมัติ)</p>
        </div>
        {onClose && (
          <button type="button" className="f-btn !px-2.5 !py-1 !text-[12px]" onClick={onClose}>ปิด</button>
        )}
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <input
          className="f-input max-w-xs !py-1.5 !text-[13px]"
          value={name}
          onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              void createGroup();
            }
          }}
          placeholder="ชื่อกลุ่มใหม่ เช่น ข่าวคู่แข่ง"
          maxLength={80}
        />
        <div className="flex items-center gap-1">
          {GROUP_COLORS.map((c) => (
            <button
              key={c.key}
              type="button"
              aria-label={`สี${c.label}`}
              onClick={() => setColor(c.key)}
              className={`h-4 w-4 rounded-full ${c.dot} ${color === c.key ? "ring-2 ring-[#0F6CBD] ring-offset-1" : "opacity-75"}`}
            />
          ))}
        </div>
        <button type="button" className="f-btn-primary !px-3 !py-1.5 !text-[13px]" disabled={busy} onClick={() => void createGroup()}>
          + เพิ่มกลุ่ม
        </button>
      </div>

      {err && <div className="mt-2"><ErrorNote text={err} /></div>}

      <div className="mt-3 divide-y divide-slate-100 rounded-lg border border-slate-200">
        {groups.map((g) => (
          <GroupManagerRow key={g.group_id} group={g} busy={busy} onRename={renameGroup} onDelete={removeGroup} />
        ))}
      </div>
    </Card>
  );
};
