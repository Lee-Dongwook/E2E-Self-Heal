import { useState } from "react";

export function OrderPromo() {
  const [applied, setApplied] = useState(false);

  return (
    <section aria-labelledby="promo-heading">
      <h2 id="promo-heading">Promotion</h2>
      <button className="promo-apply" type="button" onClick={() => setApplied(true)}>
        Apply promotion
      </button>
      <p>
        Promotion <span id="promo-status">{applied ? "Applied" : "Not applied"}</span>
      </p>
    </section>
  );
}
