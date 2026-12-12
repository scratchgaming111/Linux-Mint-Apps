use std::fs::OpenOptions;
use std::os::unix::io::AsRawFd;

// I2C_SLAVE_FORCE bypasses the kernel driver lock (same as i2cset -f)
const I2C_SLAVE_FORCE: libc::c_ulong = 0x0706;
const I2C_SMBUS: libc::c_ulong = 0x0720;
const I2C_SMBUS_READ: u8 = 1;
const I2C_SMBUS_WRITE: u8 = 0;
const I2C_SMBUS_BYTE_DATA: u32 = 2;

#[repr(C)]
union I2cSmbusData {
    byte: u8,
    word: u16,
    block: [u8; 34],
}

#[repr(C)]
struct I2cSmbusIoctlData {
    read_write: u8,
    command: u8,
    size: u32,
    data: *mut I2cSmbusData,
}

const REGISTER_SEQUENCE: &[(u8, u8)] = &[
    (0x00, 0x00), 
    (0x7f, 0x00), 
    (0x01, 0x01), 
    (0x0e, 0xc4),
    (0x0f, 0x40),
    (0x5c, 0xd9),
    (0x60, 0x10),
    (0x0a, 0x00), 
    (0x0d, 0x01),
    (0x16, 0x40), // speaker protection configuration
    (0x00, 0x01), 
    (0x17, 0xc8),
    (0x00, 0x04), 
    (0x30, 0x00),
    (0x31, 0x00),
    (0x32, 0x00),
    (0x33, 0x01),
    (0x00, 0x08), 
    (0x18, 0x00),
    (0x19, 0x00),
    (0x1a, 0x00),
    (0x1b, 0x00),
    (0x28, 0x40),
    (0x29, 0x00),
    (0x2a, 0x00),
    (0x2b, 0x00),
    (0x00, 0x0a), 
    (0x48, 0x00),
    (0x49, 0x00),
    (0x4a, 0x00),
    (0x4b, 0x00),
    (0x58, 0x40),
    (0x59, 0x00),
    (0x5a, 0x00),
    (0x5b, 0x00),
    (0x00, 0x00), 
    (0x02, 0x00), 
];

// 0x38 = left channel, 0x3d = right channel (TP3407SA board wiring)
const CHIP_ADDRESSES: &[u16] = &[0x38, 0x3d];

const MAX_RETRIES: u32 = 5;
const RETRY_DELAY: std::time::Duration = std::time::Duration::from_secs(1);

pub fn configure(bus: u8) {
    let dev_path = format!("/dev/i2c-{}", bus);

    for &addr in CHIP_ADDRESSES {
        let mut configured = false;

        for attempt in 1..=MAX_RETRIES {
            if attempt > 1 {
                // wait before retrying 
                std::thread::sleep(RETRY_DELAY);
            }

            if try_configure_chip(&dev_path, addr) {
                configured = true;
                break;
            }

            println!(
                "Attempt {}/{} failed for chip 0x{:02x}, retrying...",
                attempt, MAX_RETRIES, addr
            );
        }

        if configured {
            println!("Configured chip 0x{:02x}", addr);
        } else {
            println!(
                "Failed to configure chip 0x{:02x} after {} attempts",
                addr, MAX_RETRIES
            );
        }
    }
}

// Returns true if the chip was opened, addressed, and all registers written and verified.
fn try_configure_chip(dev_path: &str, addr: u16) -> bool {
    let file = match OpenOptions::new().read(true).write(true).open(dev_path) {
        Ok(f) => f,
        Err(_) => return false,
    };

    let fd = file.as_raw_fd();
    let ret = unsafe { libc::ioctl(fd, I2C_SLAVE_FORCE, addr as libc::c_ulong) };
    if ret < 0 {
        return false;
    }

    let expected_0a = if addr == 0x38 { 0x1e } else { 0x2e };

    for &(register, value) in REGISTER_SEQUENCE {
        // 0x0a selects the TDM audio channel, left chip uses 0x1e, right chip uses 0x2e
        let actual_value = if register == 0x0a { expected_0a } else { value };

        if !smbus_write_byte_data(fd, register, actual_value) {
            return false;
        }

        // Software reset (reg 0x01 = 0x01) needs time to settle before accepting further writes.
        if register == 0x01 && actual_value == 0x01 {
            std::thread::sleep(std::time::Duration::from_millis(10));
        } else {
            std::thread::sleep(std::time::Duration::from_millis(1));
        }
    }

    // Verify Book 0 Page 0 mode and TDM registers latched after reset.
    let reg_02 = smbus_read_byte_data(fd, 0x02);
    let reg_0a = smbus_read_byte_data(fd, 0x0a);
    let reg_0e = smbus_read_byte_data(fd, 0x0e);
    println!(
        "Chip 0x{:02x} readback: reg02={:?}, reg0a={:?}, reg0e={:?}",
        addr,
        reg_02.map(|v| format!("0x{:02x}", v)),
        reg_0a.map(|v| format!("0x{:02x}", v)),
        reg_0e.map(|v| format!("0x{:02x}", v)),
    );

    matches!(reg_02, Some(v) if (v & 0x07) == 0x00)
        && matches!(reg_0a, Some(v) if v == expected_0a)
}

fn smbus_write_byte_data(fd: i32, reg: u8, val: u8) -> bool {
    let mut data = I2cSmbusData { byte: val };
    let mut args = I2cSmbusIoctlData {
        read_write: I2C_SMBUS_WRITE,
        command: reg,
        size: I2C_SMBUS_BYTE_DATA,
        data: &mut data,
    };
    unsafe { libc::ioctl(fd, I2C_SMBUS, &mut args) >= 0 }
}

fn smbus_read_byte_data(fd: i32, reg: u8) -> Option<u8> {
    let mut data = I2cSmbusData { byte: 0 };
    let mut args = I2cSmbusIoctlData {
        read_write: I2C_SMBUS_READ,
        command: reg,
        size: I2C_SMBUS_BYTE_DATA,
        data: &mut data,
    };
    if unsafe { libc::ioctl(fd, I2C_SMBUS, &mut args) >= 0 } {
        Some(unsafe { data.byte })
    } else {
        None
    }
}
