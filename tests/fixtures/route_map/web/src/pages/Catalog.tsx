import catalog from "../client";

export function Catalog({ id }: { id: number }) {
  const reload = () => catalog.get("/items");
  return (
    <section title="fetch('/in/an/attribute')">
      Don't call fetch('/in/jsx/text') here.
      <button onClick={() => catalog.patch(`/items/${id}`)}>save</button>
      <button onClick={() => catalog.post(`/items/${id}/tags`, {})}>tag</button>
      <br />
      {/* catalog.get("/in/jsx/comment") */}
      <a onClick={() => fetch(`${CATALOG_URL}/reviews/${id}`)}>{reload.name}</a>
    </section>
  );
}
