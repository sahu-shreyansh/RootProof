# See each bug by hand

**Warning: while `B005` is on, the name field at checkout is open to SQL injection. Never switch it
on for a shop that anyone outside this machine can reach.**

Start the shop with `make up` and open http://localhost:3000. Sign in as `nora@shoplab.test`,
password `shoplab-demo`.

Switch a flag on (here `B001`), and all flags off again:

```sh
curl -X PUT localhost:8002/flags/B001 -H 'content-type: application/json' -d '{"enabled":true}'
curl -X POST localhost:8002/flags/reset
```

## B001: a payment timeout leaves the order pending

Make payments time out, and put them back afterwards:

```sh
curl -X PUT localhost:8001/config -H 'content-type: application/json' -d '{"mode":"timeout"}'
curl -X POST localhost:8001/config/reset
```

Buy a mug and wait 5 s.

- On: you land on the order page, which stays "Pending". The cart is empty.
- Off: checkout says it couldn't reach the payment provider. The cart is kept.

## B002: the checkout button is disabled below 400 px

With something in the cart, open checkout at 390 px wide, using the browser's device view.

- On: "Place order" is disabled. At 400 px and wider it works.
- Off: it works at any width.

## B003: a coupon typed in lowercase is rejected

At checkout, apply `welcome10`.

- On: "This coupon isn't valid."
- Off: 10% off.

## B004: the cart total is wrong above a quantity of 9

Put 12 mugs in the cart and open it.

- On: the line says ₹5,388 and the total says ₹4,041, which is also what an order would charge.
- Off: both say ₹5,388.

## B005: a name with an apostrophe can't place an order

Check out with the full name "Nora O'Brien".

- On: "We can't tell if your order went through", and no order is made.
- Off: the order is confirmed.
