# Your own certificate

Put two files in this folder and Blindspot uses them for HTTPS:

| File            | What it is                              |
| --------------- | --------------------------------------- |
| `fullchain.pem` | The certificate, with its intermediates |
| `privkey.pem`   | Its private key, without a passphrase   |

These are the names Let's Encrypt (certbot) uses. Copy the files rather than linking to them, with `cp -L`:

```sh
sudo cp -L /etc/letsencrypt/live/blindspot.example.com/*.pem certs/
```

A running Blindspot picks them up within about 15 seconds, with no restart. Everything here except this file is ignored by git. The details are in [Running the container](../docs/how-to/container.md#certificates).
