library ieee;
  use ieee.std_logic_1164.all;
  use ieee.numeric_std.all;

entity config_UART is
  generic (
    -- The default mode is "auto", which switches between "hex" and "binary" mode,
    -- but takes a bit more logic.
    -- Mode "bin" is the faster binary mode, but might not work on all machines/boards.
    -- Mode "auto" uses the MSB in the command byte (the 8th byte in the comload header)
    -- to set the mode.
    -- [0:auto|1:hex|2:bin]
    Mode : integer := 0;
    -- ComRate = f_CLK / Baudrate (e.g., 25 MHz/115200 Baud = 217)
    ComRate : integer := 217
  );
  port (
    CLK         : in    std_logic;
    resetn      : in    std_logic;
    Rx          : in    std_logic;
    WriteData   : out   unsigned(31 downto 0);
    ComActive   : out   std_logic;
    WriteStrobe : out   std_logic;
    Command     : out   unsigned(7 downto 0);
    ReceiveLED  : out   std_logic
  );
end entity config_UART;

architecture from_verilog of config_UART is

  constant WAIT_FOR_START_BIT    : unsigned(3 downto 0) := "0000";
  constant DELAY_AFTER_START_BIT : unsigned(3 downto 0) := "0001";
  constant GET_BIT_0             : unsigned(3 downto 0) := "0010";
  constant GET_BIT_1             : unsigned(3 downto 0) := "0011";
  constant GET_BIT_2             : unsigned(3 downto 0) := "0100";
  constant GET_BIT_3             : unsigned(3 downto 0) := "0101";
  constant GET_BIT_4             : unsigned(3 downto 0) := "0110";
  constant GET_BIT_5             : unsigned(3 downto 0) := "0111";
  constant GET_BIT_6             : unsigned(3 downto 0) := "1000";
  constant GET_BIT_7             : unsigned(3 downto 0) := "1001";
  constant GET_STOP_BIT          : unsigned(3 downto 0) := "1010";

  constant IDLE         : unsigned(2 downto 0) := "000";
  constant GET_ID_00    : unsigned(2 downto 0) := "001";
  constant GET_ID_AA    : unsigned(2 downto 0) := "010";
  constant GET_ID_FF    : unsigned(2 downto 0) := "011";
  constant GET_COMMAND  : unsigned(2 downto 0) := "100";
  constant EVAL_COMMAND : unsigned(2 downto 0) := "101";
  constant GET_DATA     : unsigned(2 downto 0) := "110";

  signal com_count         : unsigned(11 downto 0);
  signal com_tick          : std_logic;
  signal com_state         : unsigned(3 downto 0);
  signal received_word     : unsigned(7 downto 0);
  signal rx_local          : std_logic;
  signal id_reg            : unsigned(23 downto 0);
  signal command_reg       : unsigned(7 downto 0);
  signal data_reg          : unsigned(7 downto 0);
  signal ReceiveLED_Reg    : std_logic;
  signal WriteData_Reg     : unsigned(31 downto 0);
  signal WriteStrobe_Reg   : std_logic;
  signal ByteWriteStrobe   : std_logic;             -- Declared at config_UART.v:98
  signal CRCReg            : unsigned(19 downto 0); -- Declared at config_UART.v:104
  signal GetWordState      : unsigned(1 downto 0);  -- Declared at config_UART.v:94
  signal HexData           : unsigned(7 downto 0);  -- Declared at config_UART.v:60
  signal HexValue          : unsigned(4 downto 0);  -- Declared at config_UART.v:59
  signal HexWriteStrobe    : std_logic;             -- Declared at config_UART.v:61
  signal HighReg           : unsigned(3 downto 0);  -- Declared at config_UART.v:58
  signal LocalWriteStrobe  : std_logic;             -- Declared at config_UART.v:96
  signal PresentState      : unsigned(2 downto 0);  -- Declared at config_UART.v:89
  signal ReceiveState      : std_logic;             -- Declared at config_UART.v:57
  signal ReceivedByte      : unsigned(7 downto 0);  -- Declared at config_UART.v:81
  signal Start_Reg         : unsigned(31 downto 0); -- Declared at config_UART.v:75
  signal TimeToSend        : std_logic;             -- Declared at config_UART.v:83
  signal TimeToSendCounter : unsigned(14 downto 0); -- Declared at config_UART.v:84
  signal tmp_ivl_10        : std_logic;             -- Temporary created at config_UART.v:434
  signal tmp_ivl_13        : std_logic;             -- Temporary created at config_UART.v:434
  signal tmp_ivl_15        : std_logic;             -- Temporary created at config_UART.v:434
  signal tmp_ivl_18        : unsigned(31 downto 0); -- Temporary created at config_UART.v:437
  signal tmp_ivl_2         : std_logic;             -- Temporary created at config_UART.v:434
  signal tmp_ivl_21        : unsigned(28 downto 0); -- Temporary created at config_UART.v:437
  signal tmp_ivl_22        : unsigned(31 downto 0); -- Temporary created at config_UART.v:88
  signal tmp_ivl_24        : std_logic;             -- Temporary created at config_UART.v:437
  signal tmp_ivl_26        : std_logic;             -- Temporary created at config_UART.v:437
  signal tmp_ivl_28        : std_logic;             -- Temporary created at config_UART.v:437
  signal tmp_ivl_4         : std_logic;             -- Temporary created at config_UART.v:434
  signal tmp_ivl_7         : std_logic;             -- Temporary created at config_UART.v:434
  signal tmp_ivl_8         : std_logic;             -- Temporary created at config_UART.v:434
  signal b_counter         : unsigned(19 downto 0); -- Declared at config_UART.v:104
  signal blink             : unsigned(22 downto 0); -- Declared at config_UART.v:106

  alias reset_n      : std_logic is resetn;
  alias ComTick      : std_logic is com_tick;
  alias ComState     : unsigned(3 downto 0) is com_state;
  alias ReceivedWord : unsigned(7 downto 0) is received_word;
  alias RxLocal      : std_logic is rx_local;

  function ASCII2HEX (
    ASCII : unsigned(7 downto 0)
  )
  return unsigned is
  begin

    case ASCII is

      when x"30" =>

        return "00000"; -- 0

      when x"31" =>

        return "00001";

      when x"32" =>

        return "00010";

      when x"33" =>

        return "00011";

      when x"34" =>

        return "00100";

      when x"35" =>

        return "00101";

      when x"36" =>

        return "00110";

      when x"37" =>

        return "00111";

      when x"38" =>

        return "01000";

      when x"39" =>

        return "01001";

      when x"41" =>

        return "01010"; -- A

      when x"61" =>

        return "01010"; -- a

      when x"42" =>

        return "01011"; -- B

      when x"62" =>

        return "01011"; -- b

      when x"43" =>

        return "01100"; -- C

      when x"63" =>

        return "01100"; -- c

      when x"44" =>

        return "01101"; -- D

      when x"64" =>

        return "01101"; -- d

      when x"45" =>

        return "01110"; -- E

      when x"65" =>

        return "01110"; -- e

      when x"46" =>

        return "01111"; -- F

      when x"66" =>

        return "01111"; -- f

      when others =>

        -- The MSB encodes if there was an unknown code -> error
        return "10000";

    end case;

  end function ASCII2HEX;

begin

  ReceiveLED   <= ReceiveLED_Reg;
  WriteData    <= WriteData_Reg;
  WriteStrobe  <= WriteStrobe_Reg;
  Command      <= command_reg;
  tmp_ivl_10   <= tmp_ivl_7 xnor tmp_ivl_8;
  tmp_ivl_13   <= tmp_ivl_4 and tmp_ivl_10;
  tmp_ivl_15   <= tmp_ivl_2 or tmp_ivl_13;
  tmp_ivl_7    <= command_reg(7);
  ReceivedByte <= data_reg when tmp_ivl_15 = '1' else
                  HexData;
  tmp_ivl_18   <= tmp_ivl_21 & PresentState;
  tmp_ivl_24   <= '1' when tmp_ivl_18 = tmp_ivl_22 else
                  '0';
  ComActive    <= tmp_ivl_26 when tmp_ivl_24 = '1' else
                  tmp_ivl_28;
  tmp_ivl_2    <= '0';
  tmp_ivl_21   <= "00000000000000000000000000000";
  tmp_ivl_22   <= x"00000006";
  tmp_ivl_26   <= '1';
  tmp_ivl_28   <= '0';
  tmp_ivl_4    <= '1';
  tmp_ivl_8    <= '0';

  -- Generated from always process in L_hexmode (config_UART.v:293)
  process (CLK, resetn) is
  begin

    if ((not resetn) = '1') then
      ReceiveState   <= '1';
      HexData        <= x"00";
      HighReg        <= x"0";
      HexWriteStrobe <= '0';
    elsif rising_edge(CLK) then
      if (Resize(PresentState, 32) /= x"00000006") then
        ReceiveState <= '1';
      else
        if (((Resize(ComState, 32) = x"0000000A") and (ComTick = '1')) and (HexValue(4) = '0')) then
          if ((unsigned'("0000000000000000000000000000000") & ReceiveState) = x"00000001") then
            ReceiveState <= '0';
          end if;
        else
          ReceiveState <= '1';
        end if;
      end if;
      if (((Resize(ComState, 32) = x"0000000A") and (ComTick = '1')) and (HexValue(4) = '0')) then
        if ((unsigned'("0000000000000000000000000000000") & ReceiveState) = x"00000001") then
          HighReg        <= HexValue(0 + 3 downto 0);
          HexWriteStrobe <= '0';
        else
          HexData        <= HighReg & HexValue(0 + 3 downto 0);
          HexWriteStrobe <= '1';
        end if;
      else
        HexWriteStrobe <= '0';
      end if;
    end if;

  end process;

  p_sync : process (reset_n, CLK) is
  begin

    if (reset_n = '0') then
      rx_local <= '1';
    elsif rising_edge(CLK) then
      rx_local <= Rx;
    end if;

  end process p_sync;

  p_com_en : process (reset_n, CLK) is
  begin

    if (reset_n = '0') then
      com_count <= (others => '0');
      com_tick  <= '0';
    elsif rising_edge(CLK) then
      if (com_state = WAIT_FOR_START_BIT) then
        com_count <= to_unsigned(ComRate / 2, 12);
        com_tick  <= '0';
      elsif (com_count = 0) then
        com_count <= to_unsigned(ComRate, 12);
        com_tick  <= '1';
      else
        com_count <= com_count - 1;
        com_tick  <= '0';
      end if;
    end if;

  end process p_com_en;

  -- data_reg has no reset value, as in the Verilog.
  p_com : process (reset_n, CLK) is
  begin

    if (reset_n = '0') then
      com_state     <= WAIT_FOR_START_BIT;
      received_word <= (others => '0');
      id_reg        <= (others => '0');
      command_reg   <= (others => '0');
    elsif rising_edge(CLK) then

      case com_state is

        when WAIT_FOR_START_BIT =>

          if (rx_local = '0') then
            com_state     <= DELAY_AFTER_START_BIT;
            received_word <= (others => '0');
          end if;

        when DELAY_AFTER_START_BIT =>

          if (com_tick = '1') then
            com_state <= GET_BIT_0;
          end if;

        when GET_BIT_0 =>

          if (com_tick = '1') then
            com_state        <= GET_BIT_1;
            received_word(0) <= rx_local;
          end if;

        when GET_BIT_1 =>

          if (com_tick = '1') then
            com_state        <= GET_BIT_2;
            received_word(1) <= rx_local;
          end if;

        when GET_BIT_2 =>

          if (com_tick = '1') then
            com_state        <= GET_BIT_3;
            received_word(2) <= rx_local;
          end if;

        when GET_BIT_3 =>

          if (com_tick = '1') then
            com_state        <= GET_BIT_4;
            received_word(3) <= rx_local;
          end if;

        when GET_BIT_4 =>

          if (com_tick = '1') then
            com_state        <= GET_BIT_5;
            received_word(4) <= rx_local;
          end if;

        when GET_BIT_5 =>

          if (com_tick = '1') then
            com_state        <= GET_BIT_6;
            received_word(5) <= rx_local;
          end if;

        when GET_BIT_6 =>

          if (com_tick = '1') then
            com_state        <= GET_BIT_7;
            received_word(6) <= rx_local;
          end if;

        when GET_BIT_7 =>

          if (com_tick = '1') then
            com_state        <= GET_STOP_BIT;
            received_word(7) <= rx_local;
          end if;

        when GET_STOP_BIT =>

          if (com_tick = '1') then
            com_state <= WAIT_FOR_START_BIT;
          end if;

        when others =>

          com_state <= WAIT_FOR_START_BIT;

      end case;

      if (com_state = GET_STOP_BIT and com_tick = '1') then

        case PresentState is

          when GET_ID_00 =>

            id_reg(23 downto 16) <= received_word;

          when GET_ID_AA =>

            id_reg(15 downto 8) <= received_word;

          when GET_ID_FF =>

            id_reg(7 downto 0) <= received_word;

          when GET_COMMAND =>

            command_reg <= received_word;

          when GET_DATA =>

            data_reg <= received_word;

          when others =>

            null;

        end case;

      end if;
    end if;

  end process p_com;

  -- Generated from always process in config_UART (config_UART.v:229)
  p_fsm : process (resetn, CLK) is
  begin

    if (falling_edge(resetn) or rising_edge(CLK)) then
      if ((not resetn) = '1') then
        PresentState <= "000";
      else

        case PresentState is

          when "000" =>

            if ((Resize(ComState, 32) = x"00000000") and (RxLocal = '0')) then
              PresentState <= "001";
            end if;

          when "001" =>

            if (TimeToSend = '1') then
              PresentState <= "000";
            else
              if ((Resize(ComState, 32) = x"0000000A") and (ComTick = '1')) then
                PresentState <= "010";
              end if;
            end if;

          when "010" =>

            if (TimeToSend = '1') then
              PresentState <= "000";
            else
              if ((Resize(ComState, 32) = x"0000000A") and (ComTick = '1')) then
                PresentState <= "011";
              end if;
            end if;

          when "011" =>

            if (TimeToSend = '1') then
              PresentState <= "000";
            else
              if ((Resize(ComState, 32) = x"0000000A") and (ComTick = '1')) then
                PresentState <= "100";
              end if;
            end if;

          when "100" =>

            if (TimeToSend = '1') then
              PresentState <= "000";
            else
              if ((Resize(ComState, 32) = x"0000000A") and (ComTick = '1')) then
                PresentState <= "101";
              end if;
            end if;

          when "101" =>

            if ((id_reg = x"00AAFF") and ((command_reg(0 + 6 downto 0) = "0000001") or (command_reg(0 + 6 downto 0) = "0000010"))) then
              PresentState <= "110";
            else
              PresentState <= "000";
            end if;

          when "110" =>

            if (TimeToSend = '1') then
              PresentState <= "000";
            end if;

          when others =>

            null;

        end case;

      end if;
    end if;

  end process p_fsm;

  -- Generated from always process in config_UART (config_UART.v:326)
  p_checksum : process (resetn, CLK) is
  begin

    if (falling_edge(resetn) or rising_edge(CLK)) then
      if ((not resetn) = '1') then
        CRCReg    <= x"4FB00";
        b_counter <= x"4FB00";
        blink     <= "00000000000000000000000";
      else
        if (Resize(PresentState, 32) = x"00000004") then
          CRCReg    <= x"00000";
          b_counter <= x"00000";
        else
          if (False or (True and (command_reg(7) = '1'))) then
            if (((((Resize(ComState, 32) = x"0000000A") and (ComTick = '1')) and (HexValue(4) = '0')) and (Resize(PresentState, 32) = x"00000006")) and ((unsigned'("0000000000000000000000000000000") & ReceiveState) = x"00000000")) then
              CRCReg    <= CRCReg + Resize((HighReg & HexValue(0 + 3 downto 0)), 20);
              b_counter <= b_counter + x"00001";
            end if;
          else
            if (((Resize(ComState, 32) = x"0000000A") and (ComTick = '1')) and (Resize(PresentState, 32) = x"00000006")) then
              CRCReg    <= CRCReg + Resize(ReceivedWord, 20);
              b_counter <= b_counter + x"00001";
            end if;
          end if;
        end if;
        if (Resize(PresentState, 32) = x"00000006") then
          ReceiveLED_Reg <= '1';
        else
          if ((Resize(PresentState, 32) = x"00000000") and (CRCReg /= x"4FB00")) then
            ReceiveLED_Reg <= blink(22);
          else
            ReceiveLED_Reg <= '0';
          end if;
        end if;
        blink <= blink - "00000000000000000000001";
      end if;
    end if;

  end process p_checksum;

  -- Generated from always process in config_UART (config_UART.v:362)
  p_bus : process (resetn, CLK) is
  begin

    if (falling_edge(resetn) or rising_edge(CLK)) then
      if ((not resetn) = '1') then
        LocalWriteStrobe <= '0';
        ByteWriteStrobe  <= '0';
      else
        if (Resize(PresentState, 32) = x"00000005") then
          LocalWriteStrobe <= '0';
        else
          if (((Resize(PresentState, 32) = x"00000006") and (Resize(ComState, 32) = x"0000000A")) and (ComTick = '1')) then
            LocalWriteStrobe <= '1';
          else
            LocalWriteStrobe <= '0';
          end if;
        end if;
        if (False or (True and (command_reg(7) = '0'))) then
          ByteWriteStrobe <= LocalWriteStrobe;
        else
          ByteWriteStrobe <= HexWriteStrobe;
        end if;
      end if;
    end if;

  end process p_bus;

  -- Generated from always process in config_UART (config_UART.v:386)
  p_wordmode : process (resetn, CLK) is
  begin

    if (falling_edge(resetn) or rising_edge(CLK)) then
      if ((not resetn) = '1') then
        GetWordState    <= "00";
        WriteData_Reg   <= x"00000000";
        WriteStrobe_Reg <= '0';
      else
        if (Resize(PresentState, 32) = x"00000005") then
          GetWordState  <= "00";
          WriteData_Reg <= x"00000000";
        else

          case GetWordState is

            when "00" =>

              if (ByteWriteStrobe = '1') then
                WriteData_Reg(24 + 7 downto 24) <= ReceivedByte;
                GetWordState                    <= "01";
              end if;

            when "01" =>

              if (ByteWriteStrobe = '1') then
                WriteData_Reg(16 + 7 downto 16) <= ReceivedByte;
                GetWordState                    <= "10";
              end if;

            when "10" =>

              if (ByteWriteStrobe = '1') then
                WriteData_Reg(8 + 7 downto 8) <= ReceivedByte;
                GetWordState                  <= "11";
              end if;

            when "11" =>

              if (ByteWriteStrobe = '1') then
                WriteData_Reg(0 + 7 downto 0) <= ReceivedByte;
                GetWordState                  <= "00";
              end if;

            when others =>

              null;

          end case;

        end if;
        if ((ByteWriteStrobe = '1') and (Resize(GetWordState, 32) = x"00000003")) then
          WriteStrobe_Reg <= '1';
        else
          WriteStrobe_Reg <= '0';
        end if;
      end if;
    end if;

  end process p_wordmode;

  -- Generated from always process in config_UART (config_UART.v:439)
  p_timeout : process (resetn, CLK) is
  begin

    if (falling_edge(resetn) or rising_edge(CLK)) then
      if ((not resetn) = '1') then
        TimeToSendCounter <= "100000110001000";
        TimeToSendCounter <= "000000000000000";
      else
        if ((Resize(PresentState, 32) = x"00000000") or (Resize(ComState, 32) = x"0000000A")) then
          TimeToSendCounter <= "100000110001000";
          TimeToSend        <= '0';
        else
          if (Resize(TimeToSendCounter, 32) > x"00000000") then
            TimeToSendCounter <= TimeToSendCounter - "000000000000001";
            TimeToSend        <= '0';
          else
            TimeToSendCounter <= TimeToSendCounter;
            TimeToSend        <= '1';
          end if;
        end if;
      end if;
    end if;

  end process p_timeout;

end architecture from_verilog;
