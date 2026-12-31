"""Public verification key pinned in the manually installed update bootstrap."""

PUBLIC_KEY_BYTES = bytes.fromhex(
    "0f2ae74e86c78842fe722642a30599f0a890d3aabf18aef04f9c359b7d7c72fb"
)

# Separate verification key for the private GitHub release channel. The
# matching Ed25519 private key is kept outside the repository and packages.
PRIVATE_PUBLIC_KEY_BYTES = bytes.fromhex(
    "3914e4fefb03953cc36a42092d5276bcd067df641878058d01a4acd2443698cb"
)
