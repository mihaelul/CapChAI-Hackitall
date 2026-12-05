const params = new URLSearchParams(location.search);
const reason = params.get('reason') || 'locked';
const site = params.get('site') || 'this site';
const origin = params.get('origin') || '';
const until = Number(params.get('until')) || 0;

const titleEl = document.getElementById('title');
const textEl = document.getElementById('text');
const countdownEl = document.getElementById('countdown');
const backEl = document.getElementById('back');

function setText(el, before, after) {
  const strong = Object.assign(document.createElement('span'), { className: 'site', textContent: site });
  el.replaceChildren(before, strong, after);
}

function showBackLink(label) {
  if (!/^https?:\/\//.test(origin)) return;
  backEl.href = origin;
  backEl.textContent = label;
  backEl.classList.remove('hidden');
}

function format(ms) {
  const total = Math.ceil(ms / 1000);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
}

if (reason === 'left') {
  document.title = 'See you later';
  titleEl.textContent = 'No problem, see you later';
  setText(textEl, 'You left the check, so nothing was sent to ', '.');
  showBackLink('Take me back');
} else {
  document.title = 'Taking a short break';
  titleEl.textContent = "Let's take a short break";
  setText(textEl, "We couldn't confirm there's a person behind the screen, so ", ' is paused on this browser for now.');
  countdownEl.classList.remove('hidden');

  const tick = () => {
    const left = until - Date.now();
    if (left <= 0) {
      countdownEl.classList.add('hidden');
      titleEl.textContent = 'Welcome back';
      setText(textEl, 'The break is over. You can go back to ', ' and try again.');
      showBackLink(`Back to ${site}`);
      return;
    }
    countdownEl.textContent = format(left);
    setTimeout(tick, 500);
  };
  tick();
}
