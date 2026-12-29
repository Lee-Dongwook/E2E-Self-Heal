import { useState } from "react";

export function OrderReceipt() {
  const [email, setEmail] = useState("");
  const [status, setStatus] = useState("Not sent");

  function sendReceipt() {
    setStatus(email.includes("@") ? "Sent" : "Rejected");
  }

  return (
    <section aria-labelledby="receipt-heading">
      <h2 id="receipt-heading">Receipt</h2>
      <div className="receipt-field">
        <label>
          Email for the receipt
          <input
            id="receipt-email"
            type="text"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            aria-invalid={status === "Rejected"}
            aria-describedby={status === "Rejected" ? "receipt-error" : undefined}
          />
        </label>
        {status === "Rejected" && <p id="receipt-error">Enter a full email address</p>}
      </div>
      <button id="send-receipt" type="button" onClick={sendReceipt}>
        Send receipt
      </button>
      <p>
        Receipt <span id="receipt-status">{status}</span>
      </p>
    </section>
  );
}
