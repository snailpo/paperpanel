# Network Access Setup Guide

## Quick Start

The web server is already configured to accept connections from other devices on your network. Follow these steps:

### 1. Start the Web Server

```bash
./start_web_server.sh
# Or: python3 web_server.py
```

When the server starts, it will display the IP addresses you can use to access it from other devices.

### 2. Find Your Server's IP Address

If you need to find it manually:

```bash
hostname -I
```

This will show all your network IP addresses. Use the one that starts with `192.168.x.x` or `10.x.x.x`.

### 3. Access from Another PC

On your other PC (phone, laptop, etc.), open a web browser and go to:

```
http://YOUR_SERVER_IP:5000
```

For example: `http://192.168.1.100:5000`

## Firewall Configuration

If you can't access the server from other devices, you may need to allow port 5000 through your firewall.

### Ubuntu/Debian (ufw)

```bash
sudo ufw allow 5000/tcp
sudo ufw reload
```

### CentOS/RHEL (firewalld)

```bash
sudo firewall-cmd --permanent --add-port=5000/tcp
sudo firewall-cmd --reload
```

### Raspberry Pi OS

Usually no firewall by default, but if you have one:

```bash
sudo ufw allow 5000/tcp
```

## Troubleshooting

### Can't connect from another device?

1. **Check the server is running:**
   ```bash
   # On the server machine
   curl http://localhost:5000/api/check
   ```

2. **Check firewall:**
   ```bash
   # Check if port is listening
   sudo netstat -tlnp | grep 5000
   # Or
   sudo ss -tlnp | grep 5000
   ```

3. **Verify IP address:**
   - Make sure both devices are on the same network
   - Check the IP address shown when starting the server
   - Try pinging the server from the other device: `ping YOUR_SERVER_IP`

4. **Check server logs:**
   - The server will show connection attempts in the console
   - Look for any error messages

### Still having issues?

- Make sure the server is bound to `0.0.0.0` (it is by default)
- Check your router's settings if devices are on different subnets
- Try temporarily disabling the firewall to test: `sudo ufw disable` (remember to re-enable it!)

## Security Note

The web server runs in debug mode by default for development. For production use, you may want to:
- Disable debug mode
- Add authentication
- Use HTTPS
- Restrict access to specific IP addresses











