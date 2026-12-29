import Link from "next/link";

import { EmptyNote } from "@/components/status";

export default function NotFound() {
  return (
    <EmptyNote title="We couldn't find that page.">
      <Link href="/">See all products</Link>
    </EmptyNote>
  );
}
