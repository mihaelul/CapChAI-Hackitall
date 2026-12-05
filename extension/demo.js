document.getElementById('vault-form').addEventListener('submit', (e) => {
  e.preventDefault();
  const recipient = document.getElementById('recipient').value;
  const action = document.getElementById('action-type').value;
  const box = document.getElementById('receipt-box');
  box.classList.add('show');
  document.getElementById('receipt-detail').textContent =
    `Code: ${Math.random().toString(36).substring(2, 10).toUpperCase()} · Recipient: ${recipient} · Type: ${action}`;
});