import { useState } from "react";

export function OrderNotes() {
  const [notes, setNotes] = useState("");

  return (
    <section aria-labelledby="order-notes-heading">
      <h2 id="order-notes-heading">Delivery notes</h2>
      <label className="order-notes">
        Notes for the courier
        <textarea value={notes} onChange={(event) => setNotes(event.target.value)} />
      </label>
      <p>
        Notes <span id="order-notes-preview">{notes || "None"}</span>
      </p>
    </section>
  );
}
