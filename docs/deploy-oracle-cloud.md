# Put DealSkeptic online on Oracle Cloud

> **Status:** not run on a real Oracle server yet. GitHub rehearses the server part (`deploy/setup.sh`) on every push, on an Arm machine with the same version of Ubuntu. The Oracle part (`deploy/oracle.sh`) was tested against a stand-in for Oracle's command line tool.

You get a public web page with the saved reports, at a free `https://` address. It costs nothing, and there are no keys or passwords on the server.

**Visitors cannot start a review there.** A free server has no graphics card, so a review would need a paid model. To review a company, run the project on your own computer.

## 1. Create an Oracle account

Sign up at [signup.oraclecloud.com](https://signup.oraclecloud.com).

- **Home region: choose carefully.** Free servers exist only in your home region, and Oracle says you cannot change it later.
- **Card.** Oracle uses it to check who you are. It says the card is not charged unless you upgrade the account. A small temporary hold can appear. Do not choose "Upgrade" or "Pay as you go".

## 2. Paste one line

In the Oracle Console, open **Cloud Shell**: the `>_` button at the top right, then **Cloud Shell**. When the prompt appears, paste this and press Enter:

```bash
curl -fsSL https://raw.githubusercontent.com/RaneemSadeh/DealSkeptic/live/deploy/oracle.sh | bash
```

It creates one small server, one disk and one network, all from the Always Free list. After 10 to 20 minutes it prints your web address.

| If you see | Do this |
| --- | --- |
| Nothing happens, or `Could not resolve host` | At the top of Cloud Shell, set **Network** to **Public network**, and paste the line again |
| "Oracle has no free server left" | Paste the same line again in a few hours. This is common |
| "Not answering yet" | Open the address again after a few minutes |

## What runs there

- **Two containers:** the web page, and [Caddy](https://caddyserver.com), which gets the HTTPS certificate by itself.
- **Open to the internet:** ports 80 and 443 only. Nobody can log in to the server from outside.
- **Updates:** every 30 minutes the server looks at the `live` branch. GitHub moves that branch only after the tests, the quality gate and the rehearsal pass.
- **Size:** 1 processor and 3 GB of memory. Oracle may take back a free server that uses less than 20% of its processor, network **and** memory for 7 days, so a small server that is really used is safer than a large empty one.

## Remove everything

In the Console, open **Compute → Instances → dealskeptic → Terminate** and tick **Permanently delete the attached boot volume**. Then open **Networking → Virtual cloud networks → dealskeptic → Delete**.

## Later: live reviews

A server that also reviews companies needs a paid model key, the search database and the MCP server. `compose.yaml` in the main folder starts all of them. The key belongs in OCI Vault, not in a file. That setup is not written or tested yet.
