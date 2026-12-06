"use client";

import { useCallback, useRef, useState } from "react";
import { UploadCloud, FolderUp, FileCode, X } from "lucide-react";

const ALLOWED_EXT = [".gge", ".xml", ".gsfx"];

function filterAllowed(files: FileList | File[]): File[] {
  return Array.from(files).filter((f) =>
    ALLOWED_EXT.some((ext) => f.name.toLowerCase().endsWith(ext)),
  );
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} Б`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} КБ`;
  return `${(bytes / 1024 / 1024).toFixed(2)} МБ`;
}

export function AuditDropzone({
  files,
  onFilesChange,
}: {
  files: File[];
  onFilesChange: (files: File[]) => void;
}) {
  const folderInputRef = useRef<HTMLInputElement>(null);
  const filesInputRef = useRef<HTMLInputElement>(null);
  const [isDragOver, setIsDragOver] = useState(false);

  const accept = (incoming: FileList | File[]) => {
    const allowed = filterAllowed(incoming);
    if (allowed.length === 0) return;
    const existingKeys = new Set(files.map((f) => `${f.name}|${f.size}`));
    const fresh = allowed.filter((f) => !existingKeys.has(`${f.name}|${f.size}`));
    onFilesChange([...files, ...fresh]);
  };

  const removeAt = (idx: number) => {
    onFilesChange(files.filter((_, i) => i !== idx));
  };

  const onDrop = useCallback(
    (e: React.DragEvent<HTMLDivElement>) => {
      e.preventDefault();
      setIsDragOver(false);
      if (e.dataTransfer.files?.length) accept(e.dataTransfer.files);
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [files],
  );

  return (
    <div className="space-y-3">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setIsDragOver(true);
        }}
        onDragLeave={() => setIsDragOver(false)}
        onDrop={onDrop}
        className={`rounded-xl border-2 border-dashed p-8 text-center transition-colors ${
          isDragOver ? "border-emerald-500 bg-emerald-50/40" : "border-slate-300 bg-slate-50/50"
        }`}
      >
        <UploadCloud className="size-10 text-emerald-500 mx-auto mb-2" />
        <p className="text-slate-700 font-medium mb-1">
          Перетащите файлы сюда или выберите способ загрузки
        </p>
        <p className="text-xs text-slate-500 mb-1">
          Поддерживаются: .gge, .xml, .gsfx — можно выбрать сразу несколько файлов или всю папку
        </p>
        <p className="text-xs text-slate-400 mb-4">
          В диалоге выбора зажмите <kbd className="rounded bg-slate-200 px-1 font-mono">Ctrl</kbd>
          {" "}или{" "}
          <kbd className="rounded bg-slate-200 px-1 font-mono">Shift</kbd>
          {" "}для нескольких файлов; <kbd className="rounded bg-slate-200 px-1 font-mono">Ctrl+A</kbd>{" "}
          — выделить все в папке
        </p>
        <div className="flex flex-wrap gap-3 justify-center">
          <button
            type="button"
            onClick={() => folderInputRef.current?.click()}
            className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700"
          >
            <FolderUp className="size-4" /> Выбрать всю папку
          </button>
          <button
            type="button"
            onClick={() => filesInputRef.current?.click()}
            className="inline-flex items-center gap-2 rounded-lg bg-slate-600 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700"
          >
            <FileCode className="size-4" /> Выбрать несколько файлов
          </button>
        </div>

        <input
          ref={folderInputRef}
          type="file"
          multiple
          // @ts-expect-error — нестандартные атрибуты для выбора папки
          webkitdirectory=""
          // @ts-expect-error
          directory=""
          className="hidden"
          onChange={(e) => {
            if (e.target.files) accept(e.target.files);
            e.target.value = "";
          }}
        />
        <input
          ref={filesInputRef}
          type="file"
          multiple
          accept=".gge,.xml,.gsfx"
          className="hidden"
          onChange={(e) => {
            if (e.target.files) accept(e.target.files);
            e.target.value = "";
          }}
        />
      </div>

      {files.length > 0 && (
        <div className="rounded-lg border border-slate-200 bg-white">
          <div className="flex items-center justify-between border-b border-slate-100 px-3 py-2">
            <span className="text-sm font-medium text-slate-700">
              Выбрано файлов: {files.length}
            </span>
            <button
              type="button"
              onClick={() => onFilesChange([])}
              className="text-xs text-slate-500 hover:text-rose-600"
            >
              Очистить всё
            </button>
          </div>
          <ul className="max-h-56 overflow-y-auto divide-y divide-slate-50">
            {files.map((f, i) => (
              <li key={`${f.name}-${i}`} className="flex items-center justify-between px-3 py-2 text-sm">
                <span className="flex items-center gap-2 truncate">
                  <FileCode className="size-4 text-slate-400 shrink-0" />
                  <span className="truncate text-slate-800">{f.name}</span>
                </span>
                <span className="flex items-center gap-3 shrink-0">
                  <span className="text-xs text-slate-400">{formatSize(f.size)}</span>
                  <button
                    type="button"
                    onClick={() => removeAt(i)}
                    className="text-slate-400 hover:text-rose-600"
                    aria-label="Удалить файл"
                  >
                    <X className="size-4" />
                  </button>
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
