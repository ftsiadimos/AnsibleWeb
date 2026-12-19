// Ansible Lighthouse — main JS (global utilities, auto-dismiss alerts)

document.addEventListener('DOMContentLoaded', () => {
  const wrapper = document.getElementById('wrapper');
  const sidebarToggle = document.getElementById('sidebar-toggle');
  const collapsedKey = 'ansible-lighthouse-sidebar-collapsed';

  if (wrapper && sidebarToggle) {
    if (localStorage.getItem(collapsedKey) === '1') {
      wrapper.classList.add('sidebar-collapsed');
    }

    sidebarToggle.addEventListener('click', () => {
      wrapper.classList.toggle('sidebar-collapsed');
      localStorage.setItem(collapsedKey, wrapper.classList.contains('sidebar-collapsed') ? '1' : '0');
    });
  }

  // Auto-dismiss flash messages after 5 seconds
  document.querySelectorAll('.alert.alert-dismissible').forEach(el => {
    setTimeout(() => {
      const bsAlert = bootstrap.Alert.getOrCreateInstance(el);
      bsAlert.close();
    }, 5000);
  });

  // Confirm delete forms (fallback for browsers without onsubmit)
  document.querySelectorAll('form[data-confirm]').forEach(form => {
    form.addEventListener('submit', e => {
      if (!confirm(form.dataset.confirm)) e.preventDefault();
    });
  });
});
