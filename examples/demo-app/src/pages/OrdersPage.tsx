import { OrderGiftWrap } from "../components/orders/OrderGiftWrap";
import { OrderNotes } from "../components/orders/OrderNotes";
import { OrderPromo } from "../components/orders/OrderPromo";
import { OrderReceipt } from "../components/orders/OrderReceipt";
import { OrderReview } from "../components/orders/OrderReview";
import { OrderShipping } from "../components/orders/OrderShipping";

// The page the obfuscated-drift scenarios (`examples/scenarios-obfuscated`) and the
// `orders-receipt-error` pair break. It is not linked from the nav, so the other scenarios' pages
// and snapshots are unchanged by it.
export function OrdersPage() {
  return (
    <section aria-labelledby="orders-heading">
      <h1 id="orders-heading">Order</h1>
      <OrderGiftWrap />
      <OrderPromo />
      <OrderShipping />
      <OrderNotes />
      <OrderReview />
      <OrderReceipt />
    </section>
  );
}
