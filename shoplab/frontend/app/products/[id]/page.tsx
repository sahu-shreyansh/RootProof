import { ProductDetails } from "@/components/product-details";

export default async function ProductPage({ params }: { params: Promise<{ id: string }> }) {
  return <ProductDetails id={(await params).id} />;
}
