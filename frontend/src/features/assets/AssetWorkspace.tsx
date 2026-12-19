import { ImageModelSetup } from "./ImageModelSetup";
import { useCallback, useState } from "react";
import { useProject } from "../../shared/project/ProjectContext";
import { CastingPage } from "../casting/CastingPage";
import { AssetImportDialog } from "../library/AssetImportDialog";
import { LibraryPage } from "../library/LibraryPage";
import { PropsPage } from "../props/PropsPage";
import { SetDesignPage } from "../set/SetDesignPage";

const workflows = {
  actors: { label: "Actors", hint: "Cast identity", singular: "actor", Page: CastingPage },
  scenes: { label: "Scenes", hint: "World and locations", singular: "scene", Page: SetDesignPage },
  props: { label: "Props", hint: "Story objects", singular: "prop", Page: PropsPage },
};
type Workflow = keyof typeof workflows;
type Category = "library" | Workflow | "voices";
const categories = {
  library: { label: "Library", hint: "All reusable assets" },
  ...workflows,
  voices: { label: "Voices", hint: "Performance reference" },
};

export function AssetWorkspace({ mobile = false }: { mobile?: boolean }) {
  const { project, projectId } = useProject();
  const className = mobile ? "mobile-asset-workspace" : "asset-workspace";
  if (!projectId || project?.mode !== "director" || project.authoring_mode === "shot_workspace") {
    return <main className={className} aria-label="Asset Library">
      <header className="asset-workspace-header"><div><h1>Library</h1>
        <p>Import, organize and describe reusable reference images and audio.</p></div></header>
      <LibraryPage mobile={mobile} />
    </main>;
  }
  return <DirectorAssets key={projectId} projectId={projectId} mobile={mobile} />;
}

function DirectorAssets({ projectId, mobile }: { projectId: string; mobile: boolean }) {
  const [category, setCategory] = useState<Category>("library");
  const [importKind, setImportKind] = useState<Workflow | null>(null);
  // Lazy mount each workflow once. Switching tabs must not discard drafts or interrupt polling.
  const [opened, setOpened] = useState<Workflow[]>([]);
  const [requested, setRequested] = useState<Workflow | null>(null);
  const open = useCallback((kind: Workflow) => {
    setOpened(current => current.includes(kind) ? current : [...current, kind]);
    setRequested(null);
  }, []);
  function select(kind: Category) {
    setCategory(kind);
    setRequested(null);
    if (kind === "library" || kind === "voices" || opened.includes(kind)) return;
    if (document.head.querySelector('meta[name="ds-image-models"][content="managed"]')) {
      setRequested(kind);
    } else open(kind);
  }

  return <main className={mobile ? "mobile-asset-workspace" : "asset-workspace"} aria-label="Asset preparation">
    <header className="asset-workspace-header"><div>
      <h1>Assets</h1>
      <p>Prepare actors, locations, props and voices for your shots.</p>
    </div></header>
    <div className={mobile ? "mobile-asset-categories" : "asset-workspace-body"}>
      <nav className={mobile ? "mobile-category-strip" : "asset-category-rail"} aria-label="Asset categories">
        {(Object.keys(categories) as Category[]).map(kind => (
          <button key={kind} type="button" aria-label={categories[kind].label}
            aria-current={category === kind ? "page" : undefined}
            className={`${mobile ? "mobile" : "asset"}-category-main${category === kind ? " active" : ""}`}
            onClick={() => select(kind)}>
            <strong>{categories[kind].label}</strong>
            {!mobile && <span>{categories[kind].hint}</span>}
          </button>
        ))}
      </nav>
      <section className="asset-category-content">
        {category === "library" && <LibraryPage mobile={mobile} onGenerate={select} />}
        {category === "voices" && <LibraryPage lockedKind="voices" mobile={mobile} />}
        {requested && <div className="asset-preparation-panel">
          <div className="asset-workflow-toolbar">
            <button type="button" className="btn secondary" onClick={() => setImportKind(requested)}>
              Import {workflows[requested].singular}
            </button>
          </div>
          <ImageModelSetup key={requested} kind={requested} onReady={open} />
        </div>}
        {opened.map(kind => {
          const { Page, singular } = workflows[kind];
          return <div key={kind} hidden={category !== kind}
            className={mobile ? "mobile-asset-category-page" : "asset-preparation-panel"}>
            <div className="asset-workflow-toolbar">
              <span>Already have a reference?</span>
              <button type="button" className="btn secondary" onClick={() => setImportKind(kind)}>
                Import {singular}
              </button>
            </div>
            {mobile ? (
              <div className="mobile-workflow-surface"><Page onOpenLibrary={() => select("library")} /></div>
            ) : <Page onOpenLibrary={() => select("library")} />}
          </div>;
        })}
      </section>
    </div>
    {importKind && <AssetImportDialog kind={importKind} projectId={projectId}
      onClose={() => setImportKind(null)}
      onImported={() => { setImportKind(null); select("library"); }} />}
  </main>;
}
