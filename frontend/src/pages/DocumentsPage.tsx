import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Clock,
  FileText,
  Loader2,
  Lock,
  Pencil,
  RefreshCw,
  ShieldAlert,
  Trash2,
  Upload,
  X,
  XCircle,
} from "lucide-react";
import { useRef, useState, type ChangeEvent, type FormEvent } from "react";

import {
  ApiError,
  deleteDocument,
  listDocuments,
  updateDocument,
  updateDocumentAcl,
  uploadDocument,
} from "../lib/api";
import { useAuth } from "../lib/auth";
import type { DocumentResponse } from "../lib/types";

function parseAclInput(raw: string): string[] {
  return raw
    .split(",")
    .map((s) => s.trim())
    .filter((s) => s.length > 0);
}

function StatusBadge({ doc }: { doc: DocumentResponse }) {
  switch (doc.status) {
    case "READY":
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 border border-emerald-500/40 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
          <CheckCircle2 className="h-3 w-3" />
          READY
        </span>
      );
    case "PROCESSING":
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-sky-500/15 border border-sky-500/40 px-2.5 py-0.5 text-[11px] font-medium text-sky-300">
          <Loader2 className="h-3 w-3 animate-spin" />
          PROCESSING
        </span>
      );
    case "QUEUED":
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/15 border border-amber-500/40 px-2.5 py-0.5 text-[11px] font-medium text-amber-300">
          <Clock className="h-3 w-3" />
          QUEUED
        </span>
      );
    case "FAILED":
      return (
        <span
          title={doc.error_message ?? "Ingestion failed"}
          className="inline-flex items-center gap-1 rounded-full bg-rose-500/15 border border-rose-500/40 px-2.5 py-0.5 text-[11px] font-medium text-rose-300 cursor-help"
        >
          <XCircle className="h-3 w-3" />
          FAILED
        </span>
      );
    default:
      return (
        <span className="inline-flex items-center rounded-full bg-slate-800 border border-slate-700 px-2.5 py-0.5 text-[11px] font-medium text-slate-300">
          {doc.status}
        </span>
      );
  }
}

export function DocumentsPage() {
  const { token, me } = useAuth();
  const queryClient = useQueryClient();
  const isViewer = me?.user.role === "viewer";

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [aclInput, setAclInput] = useState("general");
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionSuccess, setActionSuccess] = useState<string | null>(null);

  // Inline ACL editing state
  const [editingAclDocId, setEditingAclDocId] = useState<string | null>(null);
  const [editingAclValue, setEditingAclValue] = useState("");

  // Hidden file input for Re-upload v2
  const reuploadInputRef = useRef<HTMLInputElement | null>(null);
  const [reuploadTargetDoc, setReuploadTargetDoc] =
    useState<DocumentResponse | null>(null);
  const uploadInputRef = useRef<HTMLInputElement | null>(null);

  const docsQuery = useQuery({
    queryKey: ["documents", me?.tenant.id],
    queryFn: ({ signal }) => listDocuments(token!, signal),
    enabled: Boolean(token),
    refetchInterval: (query) => {
      const docs = query.state.data?.documents;
      if (!docs) {
        return false;
      }
      const hasInFlight = docs.some(
        (d) => d.status === "QUEUED" || d.status === "PROCESSING",
      );
      return hasInFlight ? 3000 : false;
    },
  });

  const invalidateDocs = async () => {
    await queryClient.invalidateQueries({ queryKey: ["documents"] });
    await queryClient.invalidateQueries({ queryKey: ["metrics"] });
  };

  const uploadMutation = useMutation({
    mutationFn: () => {
      if (!token || !selectedFile) {
        throw new Error("Please select a file to upload.");
      }
      const groups = parseAclInput(aclInput);
      return uploadDocument(token, {
        file: selectedFile,
        title: title.trim() || undefined,
        acl_groups: groups.length > 0 ? groups : undefined,
      });
    },
    onSuccess: async (doc) => {
      setActionError(null);
      setActionSuccess(
        `Uploaded "${doc.title}" — queued for async chunking & embedding.`,
      );
      setSelectedFile(null);
      setTitle("");
      if (uploadInputRef.current) {
        uploadInputRef.current.value = "";
      }
      await invalidateDocs();
    },
    onError: (err: unknown) => {
      setActionSuccess(null);
      setActionError(
        err instanceof ApiError ? err.detail : "Failed to upload document.",
      );
    },
  });

  const aclMutation = useMutation({
    mutationFn: ({ docId, groups }: { docId: string; groups: string[] }) =>
      updateDocumentAcl(token!, docId, groups),
    onSuccess: async (doc) => {
      setActionError(null);
      setActionSuccess(`Updated ACL groups for "${doc.title}".`);
      setEditingAclDocId(null);
      await invalidateDocs();
    },
    onError: (err: unknown) => {
      setActionSuccess(null);
      setActionError(
        err instanceof ApiError ? err.detail : "Failed to update ACL groups.",
      );
    },
  });

  const reuploadMutation = useMutation({
    mutationFn: ({ docId, file }: { docId: string; file: File }) =>
      updateDocument(token!, docId, { file }),
    onSuccess: async (doc) => {
      setActionError(null);
      setActionSuccess(
        `Re-uploaded v2 of "${doc.title}" — delta sync queued.`,
      );
      setReuploadTargetDoc(null);
      await invalidateDocs();
    },
    onError: (err: unknown) => {
      setActionSuccess(null);
      setActionError(
        err instanceof ApiError ? err.detail : "Failed to re-upload document.",
      );
      setReuploadTargetDoc(null);
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (docId: string) => deleteDocument(token!, docId),
    onSuccess: async (doc) => {
      setActionError(null);
      setActionSuccess(
        `Soft-deleted "${doc.title}" and incremented tenant cache epoch.`,
      );
      await invalidateDocs();
    },
    onError: (err: unknown) => {
      setActionSuccess(null);
      setActionError(
        err instanceof ApiError ? err.detail : "Failed to delete document.",
      );
    },
  });

  const handleUploadSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!selectedFile || isViewer) {
      return;
    }
    setActionError(null);
    setActionSuccess(null);
    uploadMutation.mutate();
  };

  const startAclEdit = (doc: DocumentResponse) => {
    setEditingAclDocId(doc.id);
    setEditingAclValue(doc.acl_groups.join(", "));
    setActionError(null);
  };

  const saveAclEdit = (docId: string) => {
    const groups = parseAclInput(editingAclValue);
    if (groups.length === 0) {
      setActionError("At least one ACL group is required.");
      return;
    }
    aclMutation.mutate({ docId, groups });
  };

  const triggerReupload = (doc: DocumentResponse) => {
    setReuploadTargetDoc(doc);
    if (reuploadInputRef.current) {
      reuploadInputRef.current.value = "";
      reuploadInputRef.current.click();
    }
  };

  const handleReuploadFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file || !reuploadTargetDoc) {
      return;
    }
    setActionError(null);
    setActionSuccess(null);
    reuploadMutation.mutate({ docId: reuploadTargetDoc.id, file });
  };

  const docs = docsQuery.data?.documents ?? [];
  const hasInFlight = docs.some(
    (d) => d.status === "QUEUED" || d.status === "PROCESSING",
  );

  return (
    <div className="flex-1 overflow-y-auto p-4 sm:p-6">
      <div className="max-w-6xl mx-auto space-y-6">
        {/* Page Header */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold text-white">
              Tenant Documents
            </h1>
            <p className="text-xs sm:text-sm text-slate-400">
              Manage RLS-scoped documents, ACL visibility groups, and delta-sync
              re-uploads for{" "}
              <span className="text-slate-200 font-medium">
                {me?.tenant.name}
              </span>
              .
            </p>
          </div>
          <div className="flex items-center gap-2">
            {hasInFlight ? (
              <span className="inline-flex items-center gap-1.5 rounded-full bg-sky-500/15 border border-sky-500/30 px-2.5 py-1 text-xs text-sky-300">
                <Loader2 className="h-3 w-3 animate-spin" />
                Auto-polling every 3s
              </span>
            ) : null}
            <button
              type="button"
              onClick={() => {
                void docsQuery.refetch();
              }}
              disabled={docsQuery.isFetching}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 hover:bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${docsQuery.isFetching ? "animate-spin" : ""}`}
              />
              Refresh
            </button>
          </div>
        </div>

        {/* Prominent Free-Tier Data Privacy Notice */}
        <div
          role="note"
          className="rounded-xl border border-amber-600/50 bg-amber-950/50 px-4 py-3 text-xs sm:text-sm text-amber-100 flex items-start gap-3"
        >
          <ShieldAlert className="h-5 w-5 text-amber-400 shrink-0 mt-0.5" />
          <div className="space-y-0.5">
            <div className="font-semibold text-amber-200">
              Free-Tier Data Privacy Notice
            </div>
            <p className="text-amber-100/90 leading-relaxed">
              Free-tier Gemini API inputs may be used by Google to improve
              products — do not upload confidential PII, customer records, or
              production secrets.
            </p>
          </div>
        </div>

        {/* Feedback Banners */}
        {actionError ? (
          <div
            role="alert"
            className="rounded-lg border border-rose-700/60 bg-rose-950/60 px-4 py-2.5 text-xs sm:text-sm text-rose-200 flex items-center justify-between gap-2"
          >
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-rose-400 shrink-0" />
              <span>{actionError}</span>
            </div>
            <button
              type="button"
              onClick={() => setActionError(null)}
              className="text-rose-300 hover:text-rose-100"
              aria-label="Dismiss error"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        ) : null}

        {actionSuccess ? (
          <div className="rounded-lg border border-emerald-700/60 bg-emerald-950/50 px-4 py-2.5 text-xs sm:text-sm text-emerald-200 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" />
              <span>{actionSuccess}</span>
            </div>
            <button
              type="button"
              onClick={() => setActionSuccess(null)}
              className="text-emerald-300 hover:text-emerald-100"
              aria-label="Dismiss notification"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        ) : null}

        {/* Upload Form (or Read-Only Banner for Viewers) */}
        <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 sm:p-5 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Upload className="h-4 w-4 text-indigo-400" />
              <h2 className="text-sm font-semibold text-slate-100">
                Upload Document
              </h2>
            </div>
            <span className="text-xs text-slate-400">
              Supported: .pdf, .md, .txt
            </span>
          </div>

          {isViewer ? (
            <div className="rounded-lg border border-slate-700 bg-slate-950/80 px-4 py-3 text-xs sm:text-sm text-slate-300 flex items-center gap-2.5">
              <Lock className="h-4 w-4 text-slate-400 shrink-0" />
              <span>
                You are signed in as a{" "}
                <span className="font-semibold text-white">viewer</span>{" "}
                (read-only). Switch to an{" "}
                <span className="font-semibold text-emerald-300">editor</span>{" "}
                or <span className="font-semibold text-indigo-300">admin</span>{" "}
                persona to upload, edit ACLs, or delete documents.
              </span>
            </div>
          ) : (
            <form
              onSubmit={handleUploadSubmit}
              className="grid grid-cols-1 md:grid-cols-12 gap-3 items-end"
            >
              <div className="md:col-span-4 space-y-1.5">
                <label
                  htmlFor="doc-file"
                  className="block text-xs font-medium text-slate-300"
                >
                  File (.pdf, .md, .txt)
                </label>
                <input
                  ref={uploadInputRef}
                  id="doc-file"
                  type="file"
                  accept=".pdf,.md,.txt,text/markdown,text/plain,application/pdf"
                  required
                  onChange={(e) => setSelectedFile(e.target.files?.[0] ?? null)}
                  className="block w-full text-xs text-slate-300 file:mr-3 file:rounded-md file:border-0 file:bg-indigo-600 file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-white hover:file:bg-indigo-500 rounded-lg border border-slate-700 bg-slate-950 p-1.5"
                />
              </div>

              <div className="md:col-span-3 space-y-1.5">
                <label
                  htmlFor="doc-title"
                  className="block text-xs font-medium text-slate-300"
                >
                  Title (optional)
                </label>
                <input
                  id="doc-title"
                  type="text"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="Q4 Security Policy"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs sm:text-sm text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
                />
              </div>

              <div className="md:col-span-3 space-y-1.5">
                <label
                  htmlFor="doc-acl"
                  className="block text-xs font-medium text-slate-300"
                >
                  ACL Groups (comma-separated)
                </label>
                <input
                  id="doc-acl"
                  type="text"
                  value={aclInput}
                  onChange={(e) => setAclInput(e.target.value)}
                  placeholder="general, finance"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs sm:text-sm font-mono text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
                />
              </div>

              <div className="md:col-span-2">
                <button
                  type="submit"
                  disabled={!selectedFile || uploadMutation.isPending}
                  className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 px-4 py-2 text-xs sm:text-sm font-semibold text-white transition-colors"
                >
                  {uploadMutation.isPending ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Upload className="h-4 w-4" />
                  )}
                  Upload
                </button>
              </div>
            </form>
          )}
        </section>

        {/* Hidden input for Re-upload v2 */}
        <input
          ref={reuploadInputRef}
          type="file"
          accept=".pdf,.md,.txt,text/markdown,text/plain,application/pdf"
          onChange={handleReuploadFileChange}
          className="hidden"
          aria-hidden="true"
        />

        {/* Document Table */}
        <section className="rounded-xl border border-slate-800 bg-slate-900/70 overflow-hidden">
          <div className="px-4 py-3 border-b border-slate-800 flex items-center justify-between">
            <span className="text-sm font-semibold text-slate-100">
              Active Documents ({docsQuery.data?.total ?? 0})
            </span>
          </div>

          {docsQuery.isLoading ? (
            <div className="p-8 flex items-center justify-center gap-2 text-sm text-slate-400">
              <Loader2 className="h-4 w-4 animate-spin text-indigo-400" />
              Loading tenant documents...
            </div>
          ) : docsQuery.isError ? (
            <div className="p-6 text-sm text-rose-300">
              Failed to load documents.{" "}
              {docsQuery.error instanceof ApiError
                ? docsQuery.error.detail
                : ""}
            </div>
          ) : docs.length === 0 ? (
            <div className="p-10 text-center space-y-2 text-slate-400">
              <FileText className="h-8 w-8 text-slate-600 mx-auto" />
              <p className="text-sm font-medium text-slate-300">
                No documents found for your ACL groups
              </p>
              <p className="text-xs">
                Upload a .pdf, .md, or .txt document above to start indexing.
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs sm:text-sm">
                <thead>
                  <tr className="border-b border-slate-800 text-[11px] uppercase tracking-wider text-slate-400 bg-slate-950/50">
                    <th className="py-3 px-4 font-medium">Title</th>
                    <th className="py-3 px-3 font-medium">Status</th>
                    <th className="py-3 px-3 font-medium text-right">Chunks</th>
                    <th className="py-3 px-3 font-medium">ACL Groups</th>
                    <th className="py-3 px-4 font-medium text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/80">
                  {docs.map((doc) => {
                    const isEditingAcl = editingAclDocId === doc.id;
                    return (
                      <tr
                        key={doc.id}
                        className="hover:bg-slate-800/40 transition-colors"
                      >
                        <td className="py-3 px-4">
                          <div className="flex items-start gap-2.5">
                            <FileText className="h-4 w-4 text-indigo-400 shrink-0 mt-0.5" />
                            <div className="min-w-0">
                              <div className="font-medium text-slate-100 truncate max-w-[260px]">
                                {doc.title}
                              </div>
                              <div className="text-[11px] font-mono text-slate-500">
                                {doc.file_hash.slice(0, 12)} ·{" "}
                                {new Date(doc.created_at).toLocaleDateString()}
                              </div>
                              {doc.status === "FAILED" && doc.error_message ? (
                                <div className="mt-1 text-[11px] text-rose-300 max-w-xs">
                                  {doc.error_message}
                                </div>
                              ) : null}
                            </div>
                          </div>
                        </td>

                        <td className="py-3 px-3 whitespace-nowrap">
                          <StatusBadge doc={doc} />
                        </td>

                        <td className="py-3 px-3 text-right font-mono text-slate-300 tabular-nums">
                          {doc.chunk_count}
                        </td>

                        <td className="py-3 px-3">
                          {isEditingAcl ? (
                            <div className="flex items-center gap-1.5">
                              <input
                                type="text"
                                value={editingAclValue}
                                onChange={(e) =>
                                  setEditingAclValue(e.target.value)
                                }
                                className="w-44 rounded border border-indigo-500 bg-slate-950 px-2 py-1 text-xs font-mono text-slate-100 focus:outline-none"
                                aria-label="Edit ACL groups"
                              />
                              <button
                                type="button"
                                disabled={aclMutation.isPending}
                                onClick={() => saveAclEdit(doc.id)}
                                className="rounded bg-emerald-600 hover:bg-emerald-500 p-1 text-white"
                                title="Save ACL groups"
                              >
                                <Check className="h-3.5 w-3.5" />
                              </button>
                              <button
                                type="button"
                                onClick={() => setEditingAclDocId(null)}
                                className="rounded bg-slate-700 hover:bg-slate-600 p-1 text-slate-200"
                                title="Cancel"
                              >
                                <X className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          ) : (
                            <div className="flex flex-wrap items-center gap-1">
                              {doc.acl_groups.map((group) => (
                                <span
                                  key={group}
                                  className="rounded bg-slate-800 border border-slate-700 px-1.5 py-0.5 text-[11px] font-mono text-slate-300"
                                >
                                  {group}
                                </span>
                              ))}
                            </div>
                          )}
                        </td>

                        <td className="py-3 px-4 text-right whitespace-nowrap">
                          {isViewer ? (
                            <span className="text-[11px] text-slate-500">
                              Read-only
                            </span>
                          ) : (
                            <div className="inline-flex items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() => startAclEdit(doc)}
                                disabled={isEditingAcl}
                                className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-900 hover:bg-slate-800 px-2 py-1 text-[11px] font-medium text-slate-200 transition-colors"
                                title="Edit ACL Groups"
                              >
                                <Pencil className="h-3 w-3" />
                                ACL
                              </button>
                              <button
                                type="button"
                                onClick={() => triggerReupload(doc)}
                                disabled={reuploadMutation.isPending}
                                className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-900 hover:bg-slate-800 px-2 py-1 text-[11px] font-medium text-sky-300 transition-colors"
                                title="Re-upload v2 (Delta Sync)"
                              >
                                <Upload className="h-3 w-3" />
                                v2
                              </button>
                              <button
                                type="button"
                                onClick={() => {
                                  if (
                                    window.confirm(
                                      `Soft-delete "${doc.title}"? Its chunks will be excluded from search immediately.`,
                                    )
                                  ) {
                                    deleteMutation.mutate(doc.id);
                                  }
                                }}
                                disabled={deleteMutation.isPending}
                                className="inline-flex items-center gap-1 rounded-md border border-rose-800/60 bg-rose-950/40 hover:bg-rose-900/50 px-2 py-1 text-[11px] font-medium text-rose-300 transition-colors"
                                title="Soft-Delete Document"
                              >
                                <Trash2 className="h-3 w-3" />
                                Delete
                              </button>
                            </div>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
