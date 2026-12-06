import { useState } from "react";

// Two steps: the confirm button exists only once the dialog is open, so a failure on the first
// step says nothing about the second.
export function OrderReview() {
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState("Not reviewed");

  function confirm() {
    setOpen(false);
    setStatus("Order confirmed");
  }

  return (
    <section aria-labelledby="order-review-heading">
      <h2 id="order-review-heading">Review</h2>
      <button id="review-order" type="button" onClick={() => setOpen(true)}>
        Review order
      </button>
      {open && (
        <div role="dialog" aria-label="Confirm your order">
          <p>One item, ships in two days.</p>
          <button type="button" onClick={confirm}>
            Confirm
          </button>
        </div>
      )}
      <p>
        Status <span id="order-review-status">{status}</span>
      </p>
    </section>
  );
}
