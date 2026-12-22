import { type Schemas, useApi } from "../api/client";
import { Notice } from "../components/Page";

/** For a demo where everybody uses one key: where the text goes, and who answers. Otherwise nothing. */
export function SharedKey() {
  const { data } = useApi<Schemas["SharedKey"] | null>("/demo/shared-key", 30_000);
  if (!data?.model) return null;
  const { answering, company, left, model, paused, per_day } = data;
  return (
    <Notice kind={company ? "warn" : "info"}>
      {company && (
        <p>
          <strong>Please don't write anything personal.</strong> Tickets can be sent to {company}
          {company === "Google" && ", which may read them and use them to improve its products"}.
        </p>
      )}
      <p>
        {answering === "model"
          ? `${model} answers. Everybody here shares ${per_day} tickets a day, and ${left} are left. After that, simple rules answer.`
          : paused && left > 0
            ? "The AI model can't be reached right now, so simple rules answer new tickets."
            : "The AI answers for today are used up, so simple rules answer new tickets."}
      </p>
    </Notice>
  );
}
