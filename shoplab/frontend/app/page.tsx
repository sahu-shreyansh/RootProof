import { Suspense } from "react";

import { ProductList } from "@/components/product-list";
import { Loading } from "@/components/status";

export default function HomePage() {
  return (
    <Suspense fallback={<Loading />}>
      <ProductList />
    </Suspense>
  );
}
