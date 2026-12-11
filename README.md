# Snack Exchange

Trade snacks in a room shared by link. No sign-in.

- Open the room link and type your name. Up to 8 people can be in a room.
- The first person gets apple, banana, cookie; the second popcorn, pretzel, chocolate;
  later people get three other snacks.
- Offer one of your snacks for anyone's. They accept or decline; you can cancel.
- Before your first swap you can replace your snacks with listed ones or your own.

## Run

    python3 server.py            # http://localhost:8000

Needs Python 3.10+ and nothing else.

## Test

    python3 -m unittest test_server

## Deploy

    docker build -t snack-exchange .
    docker run -p 8000:8000 -v snack-data:/data snack-exchange

Keep `/data` on a persistent volume, otherwise rooms are lost on redeploy.
Settings: `PORT` (default 8000), `DB_PATH`. Health check: `GET /health`.

## Quick check

Two tabs of one browser count as the same browser, so use two browsers,
or one normal and one private window.

1. Type a name, create a room. Open the link in the other browser and enter a second name.
2. In the first, tap apple and popcorn, then press Offer. In the second, accept.
3. Refresh both. The first has popcorn, the second has apple, each snack appears once.
