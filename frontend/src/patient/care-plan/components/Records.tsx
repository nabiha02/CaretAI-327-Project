import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { deleteUpload, listUploads, uploadFile, uploadUrl } from "../api";
import { UPLOAD_KIND_LABEL, type UploadItem, type UploadKind } from "../types";
import { fileSize, longDate } from "../format";
import Icon from "./Icon";

const MAX_BYTES = 10 * 1024 * 1024;
type Msg = { kind: "ok" | "error"; text: string } | null;

export default function Records() {
  const [files, setFiles] = useState<UploadItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);
  const input = useRef<HTMLInputElement>(null);
  const pendingKind = useRef<UploadKind>("prescription");

  const load = () =>
    listUploads()
      .then(setFiles)
      .catch((e: Error) => setMsg({ kind: "error", text: e.message }));

  useEffect(() => {
    load();
  }, []);

  const choose = (kind: UploadKind) => {
    pendingKind.current = kind;
    input.current?.click();
  };

  const onPick = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (file.size > MAX_BYTES) return setMsg({ kind: "error", text: "That file is larger than 10 MB." });
    setBusy(true);
    setMsg(null);
    try {
      await uploadFile(pendingKind.current, file);
      setMsg({ kind: "ok", text: `${file.name} was uploaded.` });
      await load();
    } catch (err) {
      setMsg({ kind: "error", text: err instanceof Error ? err.message : "Could not upload the file." });
    } finally {
      setBusy(false);
    }
  };

  const remove = async (f: UploadItem) => {
    if (!window.confirm(`Remove ${f.filename}?`)) return;
    try {
      await deleteUpload(f.id);
      setFiles((list) => list.filter((x) => x.id !== f.id));
    } catch (err) {
      setMsg({ kind: "error", text: err instanceof Error ? err.message : "Could not remove the file." });
    }
  };

  return (
    <section className="pcard no-print" aria-labelledby="records-title">
      <div className="sec-head wrap">
        <span className="tile"><Icon name="upload" size={20} /></span>
        <div>
          <h2 id="records-title">My records</h2>
          <p className="sub">Upload an old prescription or test report (PDF, JPG, PNG or WEBP · up to 10 MB). Saved to this account on this computer. Doctor access is not connected yet.</p>
        </div>
        <div className="rec-actions">
          <button type="button" className="pbtn outline" onClick={() => choose("prescription")} disabled={busy}>
            <Icon name="upload" size={16} /> Upload old prescription
          </button>
          <button type="button" className="pbtn outline" onClick={() => choose("test_report")} disabled={busy}>
            <Icon name="upload" size={16} /> Upload test report
          </button>
        </div>
        <input ref={input} type="file" hidden accept="application/pdf,image/jpeg,image/png,image/webp" onChange={onPick} />
      </div>

      {busy && <p className="pmsg" role="status">Uploading…</p>}
      {msg && <p role={msg.kind === "error" ? "alert" : "status"} className={`pmsg ${msg.kind}`}>{msg.text}</p>}

      {files.length === 0 ? (
        !msg || msg.kind !== "error" ? <p className="sub">No records yet.</p> : null
      ) : (
        <ul className="files">
          {files.map((f) => (
            <li key={f.id}>
              {f.content_type.startsWith("image/") ? (
                <img className="thumb" src={uploadUrl(f.id, true)} alt={`Preview of ${f.filename}`} loading="lazy" />
              ) : (
                <span className="file-ic"><Icon name="file" size={18} /></span>
              )}
              <div className="file-info">
                <p className="strong">{f.filename}</p>
                <p className="tiny">
                  <span className="pill">{UPLOAD_KIND_LABEL[f.kind]}</span> {fileSize(f.size_bytes)} · {longDate(f.created_at)}
                </p>
              </div>
              {f.content_type.startsWith("image/") && <a className="pbtn outline sm" href={uploadUrl(f.id, true)} target="_blank" rel="noopener noreferrer">View</a>}
              <a className="pbtn outline sm" href={uploadUrl(f.id)} download>Download</a>
              <button type="button" className="pbtn ghost sm" onClick={() => remove(f)} aria-label={`Remove ${f.filename}`}>
                <Icon name="trash" size={16} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
