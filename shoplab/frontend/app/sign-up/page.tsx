import { Suspense } from "react";

import { AccountForm } from "@/components/account-form";

export default function SignUpPage() {
  return (
    <Suspense>
      <AccountForm mode="sign-up" />
    </Suspense>
  );
}
