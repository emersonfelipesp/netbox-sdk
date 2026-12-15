# netbox-sdk

Use NetBox from Python or your terminal. Find devices, check IP prefixes,
and update inventory without opening the web interface. The package also
includes an interactive terminal browser and an [MCP server](docs/mcp/index.md).

## Install

Use Python 3.13 or 3.14. For Python automation, run `pip install netbox-sdk`.
For the CLI, terminal browser, and MCP server, install the full package.

```sh
pip install 'netbox-sdk[all]==0.0.14'
```

This checkout supports NetBox 4.3 through 4.7 and adds **4.8 preview**
support based on [v4.8.0-beta1](https://github.com/netbox-community/netbox/releases/tag/v4.8.0-beta1).
For the preview, run `pip install '.[all]'` from this checkout instead of
installing the published package. The default remains 4.7.

## Browse inventory

Try the public demo with `nbx demo init` followed by `nbx demo dcim devices list`.
For your own NetBox, run `nbx init` and enter your instance URL and API token
when prompted. A read-only token is enough for these examples.

```sh
nbx dcim devices list -q status=active
nbx dcim devices get --id 1
nbx ipam prefixes list
nbx tui
```

Replace `1` with a device ID from the list. On NetBox 4.8, you can also list
MAC address blocks with `nbx --netbox-version 4.8 dcim mac-blocks list`.

## Find active devices in Python

Supply `NETBOX_URL` and `NETBOX_TOKEN` through your environment.
The client detects your NetBox version on the first request.

```python
import asyncio
import os

from netbox_sdk import api


async def main():
    nb = api(os.environ["NETBOX_URL"], token=os.environ["NETBOX_TOKEN"])
    try:
        async for device in nb.dcim.devices.filter(status="active"):
            print(device.id, device.name)
    finally:
        await nb.client.close()


asyncio.run(main())
```

See the [Python guide](docs/sdk/facade.md) for filtering, pagination, and updates.

## Preview a change

Replace the device ID and description with your own values.

```sh
nbx dcim devices patch --id 1 --body-json '{"description":"Core switch"}' --dry-run
```

Review the request. To apply it, use a token with edit permission and replace
`--dry-run` with `--confirm`.

[Documentation](https://emersonfelipesp.github.io/netbox-sdk/) ·
[Report an issue](https://github.com/emersonfelipesp/netbox-sdk/issues) ·
[Compatibility evidence](CERTIFICATION.md) · [Contributing](MAINTAINERS.md) ·
[Package-first promotion procedure](MAINTAINERS.md#release-process) ·
[License](LICENSE.txt)
