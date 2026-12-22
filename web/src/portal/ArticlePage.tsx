import { useEffect } from "react";
import { useLocation, useParams } from "react-router";
import { type Schemas, useApi } from "../api/client";
import { category, formatDay } from "../components/format";
import { Loaded, Notice, useTitle } from "../components/Page";
import { ArticleText } from "../components/Text";

export function ArticlePage() {
  const { id = "" } = useParams();
  const { hash } = useLocation();
  const article = useApi<Schemas["ArticleOut"]>(`/kb/${id}`);
  useTitle(article.data?.title ?? id);
  // The section arrives after the page has loaded, so the browser needs a second look at the address.
  useEffect(() => {
    if (article.data && hash) window.location.replace(hash);
  }, [article.data, hash]);
  return (
    <main id="main" className="page" style={{ maxWidth: "48rem" }}>
      <Loaded query={article}>
        {(a) => (
          <>
            <div className="stack tight">
              <h1>{a.title}</h1>
              <p className="muted">
                <span className="mono">{a.id}</span>, {category(a.category)}, last checked{" "}
                {formatDay(a.last_reviewed)} by {a.owner_team}
                {a.audience === "technician" && ", for technicians only"}
              </p>
            </div>
            {a.retired && (
              <Notice kind="warn">
                <p>This article is out of date. The help desk no longer uses it.</p>
              </Notice>
            )}
            <article className="panel" style={{ gap: "1.75rem" }}>
              {a.sections.map((s) => (
                <section key={s.number} id={`s${s.number}`} className="section">
                  <span className="section-number">§{s.number}</span>
                  <ArticleText text={s.text} />
                </section>
              ))}
            </article>
          </>
        )}
      </Loaded>
    </main>
  );
}
