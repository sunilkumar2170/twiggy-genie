import { useState, useRef, useEffect } from "react";
import { Mic, Square, Volume2 } from "lucide-react";
type Speech = {
  lang: string;
  start(): void;
  stop(): void;
  abort(): void;
  onresult: (e: {
    results: ArrayLike<ArrayLike<{ transcript: string }>>;
  }) => void;
  onerror: (e: { error: string }) => void;
  onend: () => void;
};
type SpeechWindow = Window & {
  SpeechRecognition?: new () => Speech;
  webkitSpeechRecognition?: new () => Speech;
};
export function Voice({
  onDraft,
  latest,
}: {
  onDraft: (text: string) => void;
  latest: string;
}) {
  const [lang, setLang] = useState("en-IN");
  const [active, setActive] = useState(false);
  const [notice, setNotice] = useState("");
  const recorder = useRef<Speech | null>(null);
  useEffect(
    () => () => {
      recorder.current?.abort();
      window.speechSynthesis?.cancel();
    },
    [],
  );
  function start() {
    if (active) {
      recorder.current?.stop();
      return;
    }
    const w = window as SpeechWindow;
    const Api = w.SpeechRecognition || w.webkitSpeechRecognition;
    if (!Api) {
      setNotice(
        "Speech recognition is unavailable here. Type your request below.",
      );
      return;
    }
    try {
      const r = new Api();
      recorder.current = r;
      r.lang = lang;
      r.onresult = (e) => {
        onDraft(e.results[0][0].transcript);
        setNotice(
          "Review the transcript before sending. Use the buttons for approval.",
        );
      };
      r.onend = () => setActive(false);
      r.onerror = (e) => {
        setActive(false);
        setNotice(
          e.error === "not-allowed"
            ? "Microphone permission denied. Type instead or allow access."
            : "Could not hear clearly. Try again or type.",
        );
      };
      setNotice("");
      setActive(true);
      r.start();
    } catch {
      setActive(false);
      setNotice("Microphone unavailable. You can still type.");
    }
  }
  return (
    <>
      <div className="voice">
        <button type="button" aria-pressed={active} onClick={start}>
          {active ? (
            <>
              <Square size={15} /> Recording · Stop
            </>
          ) : (
            <>
              <Mic size={17} /> Speak
            </>
          )}
        </button>
        <select
          aria-label="Speech language"
          value={lang}
          onChange={(e) => setLang(e.target.value)}
          disabled={active}
        >
          <option value="en-IN">English</option>
          <option value="hi-IN">हिन्दी</option>
        </select>
        <button
          type="button"
          disabled={!latest}
          onClick={() => {
            if (!window.speechSynthesis) {
              setNotice("Read aloud is unavailable.");
              return;
            }
            const s = new SpeechSynthesisUtterance(latest);
            s.lang = lang;
            window.speechSynthesis.cancel();
            window.speechSynthesis.speak(s);
          }}
        >
          <Volume2 size={16} /> Listen
        </button>
      </div>
      {notice && <small role="status">{notice}</small>}
    </>
  );
}
