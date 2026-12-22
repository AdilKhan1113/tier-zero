import { type ChangeEvent, useState } from "react";

export type File_ = { name: string; content: string };
const MAX_FILES = 5;
const MAX_SIZE = 500_000;

/** Text files only. They are read in the browser, so nothing binary ever reaches the agent. */
export function Attach({ id, onChange }: { id: string; onChange: (files: File_[]) => void }) {
  const [problem, setProblem] = useState("");
  const read = async (e: ChangeEvent<HTMLInputElement>) => {
    const chosen = [...(e.target.files ?? [])];
    const tooBig = chosen.find((f) => f.size > MAX_SIZE);
    if (tooBig || chosen.length > MAX_FILES) {
      setProblem(tooBig ? `${tooBig.name} is larger than 500 KB.` : `Choose up to ${MAX_FILES} files.`);
      e.target.value = "";
      return onChange([]);
    }
    setProblem("");
    onChange(await Promise.all(chosen.map(async (f) => ({ name: f.name, content: await f.text() }))));
  };
  return (
    <div className="field">
      <label htmlFor={id}>Attach a report (optional)</label>
      <input
        id={id}
        type="file"
        multiple
        accept=".txt,.log,.json,.md,.csv"
        onChange={read}
        aria-describedby={`${id}-hint`}
      />
      <span id={`${id}-hint`} className="hint">
        Text files only, for example the report that the Diagnose tool saves.
      </span>
      <span role="alert" className="bad">
        {problem}
      </span>
    </div>
  );
}
