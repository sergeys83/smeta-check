"use client";

import { useState } from "react";
import { Document, Page } from "react-pdf";
import { pdfjs } from "react-pdf";
pdfjs.GlobalWorkerOptions.workerSrc = `//unpkg.com/pdfjs-dist@${pdfjs.version}/build/pdf.worker.min.mjs`;

/** Встроенный просмотрщик PDF для сканов смет. */
export function PdfPreview({ url }: { url: string }) {
  const [numPages, setNumPages] = useState(0);

  return (
    <div className="border border-slate-200 rounded overflow-auto max-h-[80vh]">
      <Document
        file={url}
        onLoadSuccess={({ numPages }) => setNumPages(numPages)}
        loading={<div className="p-4 text-sm text-slate-400">Загрузка PDF...</div>}
      >
        {Array.from({ length: numPages }, (_, i) => (
          <Page key={i + 1} pageNumber={i + 1} width={800} />
        ))}
      </Document>
    </div>
  );
}
