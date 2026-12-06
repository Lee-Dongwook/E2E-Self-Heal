import { useState } from "react";

export function OrderGiftWrap() {
  const [wrapped, setWrapped] = useState(false);

  return (
    <section aria-labelledby="gift-wrap-heading">
      <h2 id="gift-wrap-heading">Gift wrap</h2>
      <button id="gift-wrap" type="button" onClick={() => setWrapped(true)}>
        Add gift wrap
      </button>
      <p>
        Gift wrap <span id="gift-wrap-status">{wrapped ? "Added" : "None"}</span>
      </p>
    </section>
  );
}
