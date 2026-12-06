"use client";

import { useDropzone } from "react-dropzone";
import { UploadCloud } from "lucide-react";

interface Props {
  onUpload: (files: File[]) => void;
}

/** Зона перетаскивания файлов (.pdf, .gge, .xml, .xlsx). */
export function FileDropzone({ onUpload }: Props) {
  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop: onUpload,
    accept: {
      "application/pdf": [".pdf"],
      "application/xml": [".gge", ".xml"],
      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": [".xlsx"],
      "application/vnd.ms-excel": [".xls"],
    },
  });

  return (
    <div
      {...getRootProps()}
      className="border-2 border-dashed border-slate-300 rounded-lg p-8 text-center cursor-pointer hover:border-emerald-500"
    >
      <input {...getInputProps()} />
      <UploadCloud className="size-8 text-slate-400 mx-auto mb-2" />
      <div className="text-sm text-slate-600">
        {isDragActive ? "Отпустите файлы здесь" : "Перетащите .pdf, .gge, .xlsx или нажмите"}
      </div>
    </div>
  );
}
