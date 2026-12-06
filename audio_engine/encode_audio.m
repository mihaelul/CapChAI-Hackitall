function info = encode_audio(input_wav, output_wav, key_seed, snr_db, babble_db, glimpse, noise_color, reverb, warp, total_sec, peak, comb)
% ENCODE_AUDIO  Audio CAPTCHA Anti-AI. In fisier exista UN SINGUR cuvant inteligibil.
%
% Tot ce se intampla e in banda 0-8 kHz (iesire la 16 kHz).
%
% STRATURI:
%   1. VOCEA TINTA: uscata (fara reverb), cu boost de prezenta +3 dB pe 2-4 kHz,
%      warp fin, glimpse blând si (optional) un comb foarte usor.
%   2. PAT DE ZGOMOT roz/maro cu AM lenta, cu o scobitura spectrala pe 2-3.5 kHz
%      (-8 dB) care lasa consoanele vocii curate.
%   3. MURMUR NEINTELIGIBIL: fragmente de 80-130 ms din ALTE cuvinte, INVERSATE,
%      low-pass ~2.3 kHz, cu reverb, suprapuse in tot fisierul. Pentru om = murmur
%      de fundal (nu contine cuvinte); pentru ASR = trasaturi fonetice false.
%
% CONVENTIA DE NIVEL:
%   - Vocea tinta (dupa procesarile ei) are RMS = 1, masurat doar pe fragmentele
%     active (`active_rms`).
%   - zgomot de fond : RMS pe zona vocii = 10^(-snr_db/20)
%   - murmur         : RMS pe zona vocii = 10^( babble_db/20)
%   - Nu se renormalizeaza nimic dupa mix; la final doar scalare uniforma la `peak`.
%
%   encode_audio(in, out, key_seed)           % valori implicite
%   info = encode_audio(in, out, key_seed);   % info.* = SNR-urile MASURATE
%
%   Parametri optionali:
%     snr_db      +8     SNR voce / zgomot de fond (dB). MAI MARE = MAI CURAT
%     babble_db   -12    nivelul murmurului fata de voce (dB); -10..-14 recomandat.
%                        Mai mare (spre -8) = mai toxic pentru ASR, mai obositor
%     glimpse     0.15   fractiunea timp-frecventa atenuata cu 9 dB (0..0.5)
%     noise_color 'pink' 'pink' (1/f) sau 'brown' (1/f^2)
%     reverb      0.5    reverb DOAR pe murmur (0 = uscat). Vocea tinta ramane uscata
%     warp        0.04   variatie lenta de viteza/pitch a vocii (0 = dezactivat)
%     total_sec   4.0    durata fixa; pozitia cuvantului e aleatoare
%     peak        0.80   amplitudinea maxima de iesire
%     comb        0.10   comb-filter foarte usor pe voce (0 = dezactivat)

    if nargin < 4  || isempty(snr_db),       snr_db      = 8;       end
    if nargin < 5  || isempty(babble_db),    babble_db   = -12;     end
    if nargin < 6  || isempty(glimpse),      glimpse     = 0.15;    end
    if nargin < 7  || isempty(noise_color),  noise_color = 'pink';  end
    if nargin < 8  || isempty(reverb),       reverb      = 0.5;     end
    if nargin < 9  || isempty(warp),         warp        = 0.04;    end
    if nargin < 10 || isempty(total_sec),    total_sec   = 4.0;     end
    if nargin < 11 || isempty(peak),         peak        = 0.80;    end
    if nargin < 12 || isempty(comb),         comb        = 0.10;    end

    fs = 16000;
    glimpse = min(max(glimpse, 0), 0.5);
    rand('state', key_seed);
    randn('state', key_seed);

    % ---------- 1. Vocea tinta: uscata, in prim-plan ----------
    x = load_word(input_wav, fs);
    if warp > 0,     x = time_warp(x, fs, warp);        end
    if comb > 0,     x = comb_mod(x, fs, comb);         end
    if glimpse > 0,  x = soft_glimpse(x, fs, glimpse);  end
    x = presence_boost(x, fs, 3);                        % +3 dB pe 2-4 kHz
    n_sp = length(x);

    [r_voice, vmask] = active_rms(x, fs);
    x = x / (r_voice + eps);                 % RMS vocii active = 1

    % ---------- 2. Pozitie aleatoare in fereastra fixa ----------
    total_sec = max(total_sec, n_sp / fs + 1.2);
    n_tot  = round(total_sec * fs);
    margin = round(0.4 * fs);
    onset  = margin + floor(rand() * max(1, n_tot - n_sp - 2 * margin));
    voice_full = zeros(n_tot, 1);
    voice_full(onset+1 : onset+n_sp) = x;
    vi = onset + find(vmask);

    % ---------- 3. Zgomot roz/maro cu scobitura 2-3.5 kHz si AM lenta ----------
    t   = (0:n_tot-1)' / fs;
    bed = colored_noise(n_tot, fs, noise_color);
    bed = bed .* (1 + 0.5 * sin(2*pi*(3 + 4*rand())*t + 2*pi*rand()));
    bed = bed / (sqrt(mean(bed(vi).^2)) + eps) * 10^(-snr_db / 20);

    % ---------- 4. Murmur neinteligibil: micro-fragmente inversate ----------
    [in_dir, in_name, in_ext] = fileparts(input_wav);
    d = dir(fullfile(in_dir, '*.wav'));
    pool = {};
    for k = 1:numel(d)
        if ~strcmp(d(k).name, [in_name in_ext])
            pool{end+1} = fullfile(in_dir, d(k).name);
        end
    end
    if isempty(pool), pool = {input_wav}; end        % fallback: propriul cuvant (fragmentat+inversat)
    perm = randperm(numel(pool));
    perm = perm(1 : min(6, numel(perm)));            % max 6 surse, pentru viteza
    words = cell(1, numel(perm));
    for k = 1:numel(perm)
        words{k} = load_word(pool{perm(k)}, fs);
    end
    murmur = make_murmur(words, n_tot, fs);
    murmur = lowpass_fft(murmur, fs, 1900, 2600);    % mai infundat
    if reverb > 0
        murmur = add_reverb(murmur, fs, reverb);
        murmur = murmur(1:n_tot);
    end
    murmur = murmur / (sqrt(mean(murmur(vi).^2)) + eps) * 10^(babble_db / 20);

    % ---------- 5. Mix: nicio renormalizare a raporturilor ----------
    masker = bed + murmur;
    info.voice_to_bed_db    = 20 * log10(1 / (sqrt(mean(bed(vi).^2))    + eps));
    info.voice_to_murmur_db = 20 * log10(1 / (sqrt(mean(murmur(vi).^2)) + eps));
    info.voice_to_masker_db = 20 * log10(1 / (sqrt(mean(masker(vi).^2)) + eps));

    out = voice_full + masker;
    out = out - mean(out);
    out = out / (max(abs(out)) + eps) * peak;
    audiowrite(output_wav, out, fs);
end


% =====================================================================
function m = make_murmur(words, n_tot, fs)
% fragmente 80-130 ms, inversate, fereastra Hann, 50% overlap, energie egala per fragment
    m = zeros(n_tot, 1);
    pos = 0;
    while pos < n_tot
        len = round((0.08 + 0.05 * rand()) * fs);
        xw  = words{1 + floor(rand() * numel(words))};
        if length(xw) > len
            s = 1 + floor(rand() * (length(xw) - len));
            seg = xw(s : s + len - 1);
        else
            seg = xw;
            len = length(seg);
        end
        ratio = 0.85 + 0.30 * rand();                         % varietate de pitch
        seg = fft_resample(seg, max(32, round(len * ratio)));
        len = length(seg);
        seg = flipud(seg(:));
        seg = seg / (sqrt(mean(seg.^2)) + eps);
        seg = seg .* (0.5 * (1 - cos(2*pi*(0:len-1)' / (len - 1))));
        e = min(n_tot, pos + len);
        m(pos+1 : e) = m(pos+1 : e) + seg(1 : e - pos);
        pos = pos + max(1, round(0.5 * len));
    end
end

function y = presence_boost(x, fs, gain_db)
% bump neted, centrat pe 3 kHz (2-4 kHz), +gain_db la varf
    n = length(x);
    f = (0:n-1)' * (fs / n);
    f = min(f, fs - f);
    bump = zeros(n, 1);
    r = abs(f - 3000) < 1000;
    bump(r) = 0.5 * (1 + cos(pi * (f(r) - 3000) / 1000));
    y = real(ifft(fft(x) .* (1 + (10^(gain_db/20) - 1) * bump)));
end

function y = lowpass_fft(x, fs, f_pass, f_stop)
    n = length(x);
    f = (0:n-1)' * (fs / n);
    f = min(f, fs - f);
    h = ones(n, 1);
    r = f > f_pass & f < f_stop;
    h(r) = 0.5 * (1 + cos(pi * (f(r) - f_pass) / (f_stop - f_pass)));
    h(f >= f_stop) = 0;
    y = real(ifft(fft(x) .* h));
end

function [r, mask] = active_rms(x, fs)
% RMS pe fragmentele active (anvelopa > 10% din maxim); mask compensat pentru intarziere
    w = max(1, round(0.025 * fs));
    env = filter(ones(w, 1) / w, 1, abs(x));
    dl = round(w / 2);
    env = [env(dl+1:end); zeros(dl, 1)];
    mask = env > 0.10 * max(env);
    if ~any(mask), mask = true(size(x)); end
    r = sqrt(mean(x(mask).^2));
end

function x = load_word(path, fs)
% citeste, readuce la fs, normalizeaza si taie tacerea de la capete
    [x_raw, fs_in] = audioread(path);
    x_raw = mean(x_raw, 2);
    x = fft_resample(x_raw, max(64, round(length(x_raw) * fs / fs_in)));
    x = x - mean(x);
    x = x / (max(abs(x)) + eps);
    N = length(x);
    w = max(1, round(0.02 * fs));
    env = filter(ones(w, 1) / w, 1, abs(x));
    idx = find(env > 0.10 * max(env));
    if isempty(idx), idx = [1; N]; end
    a = max(1, idx(1) - w - round(0.05 * fs));
    b = min(N, idx(end) + round(0.05 * fs));
    x = x(a:b);
    nf = min(round(0.01 * fs), floor(length(x) / 2));
    if nf > 1
        fade = 0.5 * (1 - cos(pi * (0:nf-1)' / nf));
        x(1:nf)         = x(1:nf)         .* fade;
        x(end-nf+1:end) = x(end-nf+1:end) .* flipud(fade);
    end
end

function y = time_warp(x, fs, eps_w)
% viteza locala 1 +- eps_w, lent (1-4 Hz) => pitch si ritm usor instabile
    n = length(x);
    t = (0:n-1)' / fs;
    r = 1 + eps_w * (sin(2*pi*(1.1 + 1.5*rand())*t + 2*pi*rand()) ...
                   + 0.6 * sin(2*pi*(2.5 + 2.0*rand())*t + 2*pi*rand())) / 1.6;
    s = cumsum(r);
    s = s - s(1) + 1;
    y = interp1((1:n)', x, min(s, n), 'linear', 0);
end

function y = comb_mod(x, fs, amount)
% y = x + amount * x(t - d(t)),  d(t) ~ 0.4..1.4 ms, balansoar lent
    n = length(x);
    t = (0:n-1)' / fs;
    d = (0.9 + 0.5 * sin(2*pi*(0.5 + rand())*t + 2*pi*rand())) * 1e-3 * fs;
    idx = max((1:n)' - d, 1);
    y = x + amount * interp1((1:n)', x, idx, 'linear', 0);
end

function y = soft_glimpse(x, fs, frac)
% 6 benzi; fiecare e atenuata cu 9 dB (NU eliminata, NU umpluta cu zgomot) pe
% o fractiune `frac` din timp, periodic (~7-13 Hz, faza random).
    edges = [100 400 900 1600 2700 4300 7800];
    n = length(x);
    t = (0:n-1)' / fs;
    c = cos(pi * (1 - frac));
    wr = 0.3;
    fl = 10^(-9/20);
    y = zeros(n, 1);
    for b = 1:6
        sb = bandpass_fft(x, fs, edges(b), edges(b+1));
        P  = 0.08 + 0.05 * rand();
        ph = 2 * pi * rand();
        g  = min(max((cos(2*pi*t/P + ph) - c) / wr, 0), 1);
        y  = y + sb .* (fl + (1 - fl) * g);
    end
end

function y = add_reverb(x, fs, amount)
% reverberatie scurta (80 ms, pre-delay 4 ms); IR normalizata => wet are ~ acelasi RMS ca x
    L = round(0.08 * fs);
    ir = randn(L, 1) .* exp(-(0:L-1)' / (0.02 * fs));
    ir(1:round(0.004 * fs)) = 0;
    ir = ir / (norm(ir) + eps);
    n = length(x);
    nf = n + L;
    wet = real(ifft(fft(x, nf) .* fft(ir, nf)));
    y = [x; zeros(L, 1)] + amount * wet;
end

function y = bandpass_fft(x, fs, f1, f2)
    n = length(x);
    f = (0:n-1)' * (fs / n);
    f = min(f, fs - f);
    y = real(ifft(fft(x) .* double(f >= f1 & f < f2)));
end

function y = colored_noise(n, fs, color)
% zgomot roz/maro 60-7800 Hz, cu scobitura de -8 dB centrata pe 2.75 kHz (2-3.5 kHz)
    f = (0:n-1)' * (fs / n);
    f = min(f, fs - f);
    f_safe = max(f, 60);
    if strcmpi(color, 'brown')
        tilt = (500 ./ f_safe) .^ 1.0;    % amplitudine ~ 1/f  => putere 1/f^2
    else
        tilt = (500 ./ f_safe) .^ 0.5;    % amplitudine ~ 1/sqrt(f) => putere 1/f
    end
    scoop = ones(n, 1);
    r = abs(f - 2750) < 1000;
    scoop(r) = 1 - (1 - 10^(-8/20)) * 0.5 .* (1 + cos(pi * (f(r) - 2750) / 1000));
    msk = double(f >= 60 & f <= 7800);
    y = real(ifft(fft(randn(n, 1)) .* tilt .* scoop .* msk));
    y = y / (sqrt(mean(y.^2)) + eps);
end

function y = fft_resample(x, n_out)
    x = x(:);
    n = length(x);
    X = fft(x);
    m = min(n, n_out);
    nh = floor((m - 1) / 2);
    Y = zeros(n_out, 1);
    Y(1) = X(1);
    Y(2:nh+1) = X(2:nh+1);
    Y(n_out-nh+1:n_out) = X(n-nh+1:n);
    if mod(m, 2) == 0
        if n_out > n
            Y(n/2+1)       = X(n/2+1) / 2;
            Y(n_out-n/2+1) = X(n/2+1) / 2;
        else
            Y(n_out/2+1) = (X(n_out/2+1) + X(n-n_out/2+1)) / 2;
        end
    end
    y = real(ifft(Y)) * (n_out / n);
end