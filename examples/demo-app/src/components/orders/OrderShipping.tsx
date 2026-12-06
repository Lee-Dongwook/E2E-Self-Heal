import { useState } from "react";

// `data-v-*` mimics the scoped-style attribute some build tools generate per component; its
// value changes whenever the component's styles do.
export function OrderShipping() {
  const [method, setMethod] = useState("Standard");

  return (
    <section aria-labelledby="shipping-heading">
      <h2 id="shipping-heading">Shipping</h2>
      <button data-v-1a2b3c="" type="button" onClick={() => setMethod("Express")}>
        Express shipping
      </button>
      <p>
        Shipping <span id="shipping-method">{method}</span>
      </p>
    </section>
  );
}
