function encode_audio(input_wav, output_wav, key_seed)
    fs_proc = 16000; % Frecventa interna a AI-ului (limita Nyquist = 8000 Hz)
    fs_out  = 44100; % Frecventa de iesire

    % Initializam generatorul aleatoriu cu cheia unica a acestei sesiuni
    rand('state', key_seed);
    randn('state', key_seed);

    %% 0. Citire WAV si pastrarea benzii complete a AI-ului (220 - 7500 Hz)
    [x_raw, fs_in] = audioread(input_wav);
    x_raw = mean(x_raw, 2);
    t_in  = (0:length(x_raw)-1)' / fs_in;
    t_16k = (0:floor(t_in(end)*fs_proc))' / fs_proc;
    x = interp1(t_in, x_raw, t_16k, 'pchip');

    x = x - mean(x);
    x = x / (max(abs(x)) + eps);
    N = length(x);

    freqs_16 = (0:N-1)' * (fs_proc / N);
    freqs_s16 = min(freqs_16, fs_proc - freqs_16);
    bp_filt = double(freqs_s16 >= 220 & freqs_s16 <= 7500);
    bp_filt = bp_filt .* (1 + 0.55 * exp(-0.5 * ((freqs_s16 - 3000)/1600).^2));
    x_clean = real(ifft(fft(x) .* bp_filt));
    x_clean = x_clean / (max(abs(x_clean)) + eps);

    %% 1. MODUL 1: Distorsionat pe vocale, consoane 100% intacte pt AI
    win_len   = 400; % 25 ms la 16 kHz
    hop_len   = 100; % 6.25 ms (suprapunere 75%)
    nfft      = 400;
    half_nfft = nfft / 2 + 1;
    freqs_bin = (0:half_nfft-1)' * (fs_proc / nfft);
    win       = 0.5 * (1 - cos(2 * pi * (0:win_len-1)' / win_len));

    x_pad   = [x_clean; zeros(win_len, 1)];
    x_scram = zeros(N + win_len, 1);
    win_sum = zeros(N + win_len, 1);

    for s_idx = 1 : hop_len : N
        idx = s_idx : (s_idx + win_len - 1);
        frame = x_pad(idx) .* win;
        X = fft(frame, nfft);
        mag = abs(X(1:half_nfft));

        zcr = sum(abs(diff(sign(x_pad(idx))))) / (2 * win_len);
        e_low  = sum(mag(freqs_bin <= 1200).^2) + eps;
        e_high = sum(mag(freqs_bin > 2200).^2);
        is_consonant = (zcr > 0.17) || ((e_high / e_low) > 0.38);

        if is_consonant
            X_half = X(1:half_nfft);
        else
            rand_ph = exp(1j * 2 * pi * rand(half_nfft, 1));
            X_half = mag .* rand_ph;
        end

        X_half(1) = real(X_half(1));
        X_half(half_nfft) = real(X_half(half_nfft));
        X_full = [X_half; conj(X_half(half_nfft-1 : -1 : 2))];

        f_rec = real(ifft(X_full, nfft));
        x_scram(idx) = x_scram(idx) + f_rec .* win;
        win_sum(idx) = win_sum(idx) + win.^2;
    end
    x_garbled = x_scram(1:N) ./ max(win_sum(1:N), 1e-3);
    x_garbled = x_garbled / (max(abs(x_garbled)) + eps);

    %% 2. Upsampling la 44.1 kHz + Bariera Nyquist (8.15 - 15.5 kHz)
    N_out = floor(t_16k(end) * fs_out) + 1;
    t_out = (0:N_out-1)' / fs_out;
    freqs_44 = (0:N_out-1)' * (fs_out / N_out);
    freqs_s44 = min(freqs_44, fs_out - freqs_44);

    v_clean_44   = interp1(t_16k, x_clean,   t_out, 'pchip');
    v_garbled_44 = interp1(t_16k, x_garbled, t_out, 'pchip');

    W_high = fft(randn(N_out, 1));
    f_high = (freqs_s44 / 10000).^1.5;
    f_high(freqs_s44 < 8150 | freqs_s44 > 15500) = 0;
    noise_nyquist = real(ifft(W_high .* f_high));
    noise_nyquist = noise_nyquist / (sqrt(mean(noise_nyquist.^2)) + eps);

    win_env = max(1, round(0.025 * fs_out));
    env_44 = filter(ones(win_env, 1) / win_env, 1, abs(v_clean_44));
    act_44 = env_44 > 0.12 * max(env_44);
    if ~any(act_44), act_44 = true(N_out, 1); end

    v_clean_44   = v_clean_44   / (sqrt(mean(v_clean_44(act_44).^2)) + eps);
    v_garbled_44 = v_garbled_44 / (sqrt(mean(v_garbled_44(act_44).^2)) + eps);

    %% 3. Alegere dinamica a modului de camuflare pe baza cheii
    if rand() > 0.5
        out_audio = v_garbled_44 + 1.15 * noise_nyquist;
    else
        out_audio = (0.14 * v_clean_44) + 1.25 * noise_nyquist;
    end

    out_audio = out_audio / (max(abs(out_audio)) + eps) * 0.90;
    audiowrite(output_wav, out_audio, fs_out);
end