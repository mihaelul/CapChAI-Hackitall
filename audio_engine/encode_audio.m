function info = encode_audio(input_wav, output_wav, key_seed, snr_db, babble_db, glimpse, noise_color, reverb, warp, total_sec, peak)
% ENCODE_AUDIO  Audio CAPTCHA Anti-AI, vocea clara pentru om.
%
% Tot ce se intampla e in banda 0-8 kHz (iesire la 16 kHz).
%
% CONVENTIA DE NIVEL (valabila pentru toti parametrii):
%   - Vocea tinta, dupa propriile procesari (warp/glimpse/reverb), se normalizeaza
%     la RMS = 1, masurat DOAR pe fragmentele active ale vocii (fara pauze).
%   - Fiecare strat de masca se scaleaza separat fata de aceasta referinta:
%        zgomot de fond :  RMS pe zona vocii = 10^(-snr_db/20)
%        fiecare distractor: RMS propriu     = 10^( babble_db/20)
%   - Nimic nu se mai renormalizeaza dupa ce se aduna mastile. La final doar
%     scalam uniform la `peak` (nu schimba niciun raport).
%
%   encode_audio(in, out, key_seed)           % valori implicite
%   info = encode_audio(in, out, key_seed);   % info.* = SNR-urile MASURATE
%
%   Parametri optionali:
%     snr_db      +8     SNR voce / zgomot roz-maro de fond (dB). MAI MARE = MAI CURAT
%                        (+4 destul de zgomotos, +12 foarte curat).
%     babble_db   -6     nivelul fiecarui distractor vocal fata de voce (dB).
%                        -6 = distractorul e cu 6 dB mai incet decat vocea tinta.
%                        MAI MARE (spre 0) = mai greu pentru AI si pentru om.
%     glimpse     0.15   fractiunea de timp-frecventa atenuata blând (-9 dB, FARA
%                        zgomot de umplere), 0..0.5. 0 = dezactivat.
%     noise_color 'pink' 'pink' (1/f) sau 'brown' (1/f^2)
%     reverb      0.45   cantitatea de reverberatie scurta (80 ms), 0 = uscat
%     warp        0.04   variatie lenta de viteza/pitch a vocii (0 = dezactivat)
%     total_sec   4.0    durata fixa; pozitia cuvantului e aleatoare
%     peak        0.80   amplitudinea maxima de iesire
 
    if nargin < 4  || isempty(snr_db),       snr_db      = 8;       end
    if nargin < 5  || isempty(babble_db),    babble_db   = -6;      end
    if nargin < 6  || isempty(glimpse),      glimpse     = 0.15;    end
    if nargin < 7  || isempty(noise_color),  noise_color = 'pink';  end
    if nargin < 8  || isempty(reverb),       reverb      = 0.45;    end
    if nargin < 9  || isempty(warp),         warp        = 0.04;    end
    if nargin < 10 || isempty(total_sec),    total_sec   = 4.0;     end
    if nargin < 11 || isempty(peak),         peak        = 0.80;    end
 
    fs = 16000;
    glimpse = min(max(glimpse, 0), 0.5);
    rand('state', key_seed);
    randn('state', key_seed);
 
    % ---------- 1. Vocea tinta (usor procesata) ----------
    x = load_word(input_wav, fs);
    if warp > 0,     x = time_warp(x, fs, warp);        end
    if glimpse > 0,  x = soft_glimpse(x, fs, glimpse);  end
    if reverb > 0,   x = add_reverb(x, fs, reverb);     end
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
    vi = onset + find(vmask);                % indicii vocii active in fisierul final
 
    % ---------- 3. Zgomot roz/maro de fond, cu AM lenta ----------
    t   = (0:n_tot-1)' / fs;
    bed = colored_noise(n_tot, fs, noise_color);
    bed = bed .* (1 + 0.5 * sin(2*pi*(3 + 4*rand())*t + 2*pi*rand()));
    % RMS-ul patului MASURAT pe zona vocii = 10^(-snr_db/20)  (=> SNR voce/pat = snr_db)
    bed = bed / (sqrt(mean(bed(vi).^2)) + eps) * 10^(-snr_db / 20);
 
    % ---------- 4. Distractori vocali (cocktail party) ----------
    % Alte cuvinte (inainte, nu inversate), unul MULT mai gros si unul MULT mai
    % subtire decat vocea tinta, suprapuse peste/langa cuvant. Urechea le separa
    % dupa pitch/timbru si urmareste vocea naturala; un ASR cu un singur canal
    % le amesteca in acelasi sir de tokeni.
    babble = zeros(n_tot, 1);
    [in_dir, in_name, in_ext] = fileparts(input_wav);
    d = dir(fullfile(in_dir, '*.wav'));
    others = {};
    for k = 1:numel(d)
        if ~strcmp(d(k).name, [in_name in_ext])
            others{end+1} = fullfile(in_dir, d(k).name);
        end
    end
    perm = randperm(max(1, numel(others)));
    for k = 1:2
        if isempty(others)
            xb = flipud(load_word(input_wav, fs));          % fallback: propriul cuvant inversat
        else
            xb = load_word(others{perm(1 + mod(k-1, numel(perm)))}, fs);
        end
        if k == 1
            ratio = 1.30 + 0.15 * rand();    % voce mult mai groasa (si mai lenta)
        else
            ratio = 0.68 + 0.10 * rand();    % voce mult mai subtire (si mai rapida)
        end
        xb = fft_resample(xb, max(64, round(length(xb) * ratio)));
        xb = xb / (active_rms(xb, fs) + eps) * 10^(babble_db / 20);   % RMS propriu = babble_db
        L  = min(length(xb), n_tot);
        xb = xb(1:L);
        p  = onset + round((rand() - 0.5) * 0.8 * (n_sp + L));        % se suprapune cu cuvantul
        p  = min(max(p, 0), n_tot - L);
        babble(p+1 : p+L) = babble(p+1 : p+L) + xb;
    end
 
    % ---------- 5. Mix: nicio renormalizare a raporturilor ----------
    masker = bed + babble;
    info.voice_to_bed_db    = 20 * log10(1 / (sqrt(mean(bed(vi).^2))    + eps));
    info.voice_to_masker_db = 20 * log10(1 / (sqrt(mean(masker(vi).^2)) + eps));
 
    out = voice_full + masker;
    out = out - mean(out);
    out = out / (max(abs(out)) + eps) * peak;     % scalare uniforma (pastreaza SNR-urile)
    audiowrite(output_wav, out, fs);
end
 
 
% =====================================================================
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
 
function y = soft_glimpse(x, fs, frac)
% 6 benzi; fiecare e atenuata cu 9 dB (NU eliminata, NU umpluta cu zgomot) pe
% o fractiune `frac` din timp, periodic (~7-12 Hz, faza random). Consoanele
% raman audibile; spectrograma ASR primeste insa mici "pete" cu energie mai mica.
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
    f = (0:n-1)' * (fs / n);
    f = min(f, fs - f);
    f_safe = max(f, 60);
    if strcmpi(color, 'brown')
        tilt = (500 ./ f_safe) .^ 1.0;    % amplitudine ~ 1/f  => putere 1/f^2
    else
        tilt = (500 ./ f_safe) .^ 0.5;    % amplitudine ~ 1/sqrt(f) => putere 1/f
    end
    msk = double(f >= 60 & f <= 7800);
    y = real(ifft(fft(randn(n, 1)) .* tilt .* msk));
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
 