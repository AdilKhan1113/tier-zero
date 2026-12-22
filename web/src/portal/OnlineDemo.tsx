import { type Schemas, useApi, useSend } from "../api/client";
import { Notice, Problem } from "../components/Page";

/** For a demo on the internet that all visitors share. Nothing on your own machine. */
export function OnlineDemo({ startOver = false }: { startOver?: boolean }) {
  const { data } = useApi<Schemas["OnlineDemo"] | null>("/demo/online", 15_000);
  const send = useSend("/demo/start-over");
  if (data?.used === undefined) return null;
  return (
    <>
      <Notice kind="warn">
        <p>
          <strong>This demo is open to everyone.</strong> Other visitors can read what you write, so please
          don't enter anything personal.
        </p>
        {startOver && <p>Simple rules answer here. The version with an AI model runs on your own machine.</p>}
        {startOver && data.used && (
          <>
            <p>Somebody has already used it. You can start over with fresh tickets.</p>
            <div>
              <button
                type="button"
                className="button"
                disabled={send.isPending}
                onClick={() => send.mutate()}
              >
                {send.isPending ? "Starting over. This can take a minute…" : "Start over"}
              </button>
            </div>
          </>
        )}
        {startOver && data.source && (
          <p>
            <a href={data.source}>Look at the code</a>
          </p>
        )}
      </Notice>
      <Problem error={send.error} />
    </>
  );
}
