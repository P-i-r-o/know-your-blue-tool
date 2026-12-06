# Know Your Blue Tool

See and change the settings of Bosch Professional chargers and power tools that
have Bluetooth, from a single web page on your computer. No installation, no
account, and nothing is sent over the internet.

> **Unofficial.** This project is not made, approved or supported by Bosch.
> "Bosch" is their trademark. Use it only with your own devices and at your own
> risk: wrong settings can change how a tool behaves and may affect its safety or
> warranty.
>
> **Made with AI.** Tested by human.

## What you need

- A computer with Bluetooth.
- **Google Chrome** or **Microsoft Edge**. Firefox and Safari (including every
  browser on iPhone and iPad) do not work.

## How to use it

1. **Download the page.** Open [`web/know-your-blue-tool.html`](web/know-your-blue-tool.html) here on GitHub
   and click the **Download raw file** button (the arrow pointing down).
2. **Open the downloaded file** with Chrome or Edge. If another browser opens it,
   right-click the file and choose *Open with*.
3. **Wake your device.** For a power tool, insert the battery and briefly pull
   the trigger. Close the Bosch app on your phone, otherwise the device may be
   busy and invisible.
4. Click **Add device**, pick it in the list the browser shows, and confirm.
5. The page shows what your device offers. You can choose English, German or
   Polish at the top.

Simple settings are saved as soon as you change them. Speeds and the favourite
mode are saved when you click their button. You can add several devices and
switch between them.

**Changing speeds** needs a one time permission: click **Authorize** and, within
ten seconds, press a button on the tool.

## What you can do

- **Chargers:** see the battery type, charge and temperature; choose the charging
  mode; switch the "charging finished" tone.
- **Power tools:** see usage statistics such as running time; set panel and work
  light, speeds, the favourite mode of rotary hammers and more.

What appears depends on the device.

## Be careful

- After changing speeds, check them before you use the tool, and never go above
  what your blade or disc is made for.
- Switching **KickBack Control** off removes a protection against injury.
- **Motor lock** stops the tool from working until you switch it off again.
- **Factory reset** restores the original settings.
- Do not use PIN functions to experiment.

## If something does not work

| Problem | Try this |
| --- | --- |
| The device is not in the list | Wake it again, move it closer, close the Bosch app on other devices. As a last resort tick **Troubleshooting** to list all Bluetooth devices |
| The connection drops | Devices fall asleep when unused. Wake it and click **Connect** |
| A value shows as missing | Click **Refresh**; some messages get lost, especially far from the computer |
| Nothing happens at all | Check that you use Chrome or Edge and that Bluetooth is switched on |

## Tested with

GAL 18V-160 C, GSR 18V-85 C, GKT 18V-52 GC, GKS 18V-68 GC. GBH 18V-34 CF
 GWS 18V-15 SC.

## Sharing information about a problem

The **Diagnostics** button collects readings as text without serial numbers. The
**frame log** at the bottom of the page does contain serial numbers, so do not
post it publicly. The page remembers an authorization in your browser.

## For developers

There is also a Python library. See the [developer notes](docs/DEVELOPMENT.md).
