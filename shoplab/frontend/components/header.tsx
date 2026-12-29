import Link from "next/link";
import { Suspense } from "react";

import { AccountLinks } from "./account-links";
import styles from "./header.module.css";
import { Notice } from "./notice";
import { SearchBox } from "./search-box";

export function Header() {
  return (
    <header className={styles.header}>
      <Notice />
      <div className={styles.bar}>
        <Link href="/" className={styles.brand}>
          ShopLab
        </Link>
        <Suspense>
          <SearchBox />
        </Suspense>
        <AccountLinks />
      </div>
    </header>
  );
}
