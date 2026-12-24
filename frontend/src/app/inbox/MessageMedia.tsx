"use client";

import { useEffect, useState } from "react";
import { Download } from "lucide-react";
import { chatApi } from "@/services/api";

export interface MediaMessage {
  id: string;
  message_type: string;
  mime_type?: string | null;
  filename?: string | null;
}

const INLINE = ["image", "sticker", "video", "audio"];

/** An attachment. The API needs a token to serve it, so it is fetched and shown from memory. */
export function MessageMedia({ message }: { message: MediaMessage }) {
  const inline = INLINE.includes(message.message_type);
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!inline) return;
    let objectUrl: string | null = null;
    let cancelled = false;
    chatApi.media(message.id)
      .then(({ data }) => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(data);
        setUrl(objectUrl);
      })
      .catch(() => !cancelled && setFailed(true));
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [message.id, inline]);

  const download = async () => {
    try {
      const { data } = await chatApi.media(message.id);
      const objectUrl = URL.createObjectURL(data);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = message.filename || "attachment";
      link.click();
      setTimeout(() => URL.revokeObjectURL(objectUrl), 10_000);
    } catch {
      setFailed(true);
    }
  };

  if (failed) return <p className="text-xs text-gray-400 italic">This attachment is no longer available.</p>;
  if (!inline) {
    return (
      <button onClick={download} className="flex items-center gap-2 text-sm text-green-700 underline break-all text-left">
        <Download size={14} className="flex-shrink-0" />
        {message.filename || "Download attachment"}
      </button>
    );
  }
  if (!url) return <div className="w-48 h-24 rounded-lg bg-gray-200/60 animate-pulse" />;
  if (message.message_type === "video") return <video src={url} controls className="max-h-64 rounded-lg" />;
  if (message.message_type === "audio") return <audio src={url} controls className="max-w-full" />;
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={url} alt={message.filename || "Photo"} className="max-h-64 rounded-lg" />;
}
