#!/usr/bin/env python3
"""
Genera un certificado TLS autofirmado para el escucha HTTPS de servidor.py.

Válido de 2010 a 2049 (por si el reloj del lector está desajustado tras el
reset) para *.mundoreader.com, *.nubico.com, *.bq.com y 10.42.0.1.
NO es de confianza para el lector: sirve para ver si valida certificados.
Si los valida, el handshake fallará y servidor.py registrará el host (SNI)
y el motivo; si no los valida, veremos la petición HTTPS completa.

Uso:  python3 genera_cert.py      -> certificado.pem y clave.pem junto al script
Requiere el paquete 'cryptography' (python3-cryptography).
"""
import datetime
import ipaddress
import os

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

AQUI = os.path.dirname(os.path.abspath(__file__))
NOMBRES = ["landing.mundoreader.com", "mundoreader.com", "*.mundoreader.com",
           "nubico.com", "*.nubico.com", "bq.com", "*.bq.com"]

clave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
sujeto = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, NOMBRES[0])])
cert = (
    x509.CertificateBuilder()
    .subject_name(sujeto)
    .issuer_name(sujeto)
    .public_key(clave.public_key())
    .serial_number(x509.random_serial_number())
    .not_valid_before(datetime.datetime(2010, 1, 1))
    .not_valid_after(datetime.datetime(2049, 12, 31))
    .add_extension(x509.SubjectAlternativeName(
        [x509.DNSName(n) for n in NOMBRES]
        + [x509.IPAddress(ipaddress.ip_address("10.42.0.1"))]), critical=False)
    .sign(clave, hashes.SHA256())
)

ruta_cert = os.path.join(AQUI, "certificado.pem")
ruta_clave = os.path.join(AQUI, "clave.pem")
with open(ruta_cert, "wb") as f:
    f.write(cert.public_bytes(serialization.Encoding.PEM))
fd = os.open(ruta_clave, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "wb") as f:
    f.write(clave.private_bytes(serialization.Encoding.PEM,
                                serialization.PrivateFormat.TraditionalOpenSSL,
                                serialization.NoEncryption()))
print(f"Escrito {ruta_cert} y {ruta_clave}")
